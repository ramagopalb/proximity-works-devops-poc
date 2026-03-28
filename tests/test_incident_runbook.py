"""
Test suite for Incident Runbook — 27 test cases covering:
- Incident opening and severity validation
- Runbook step lifecycle (add, start, complete, fail)
- Incident status transitions (open → investigating → mitigated → resolved)
- Escalation logic
- SLA breach detection
- MTTR calculation
- Post-mortem generation
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from sre.incident_runbook import (
    IncidentRunbook, Incident, RunbookStep,
    IncidentSeverity, IncidentStatus, StepStatus,
    EscalationLevel, SLA_TARGETS
)


@pytest.fixture
def rb():
    """Fresh IncidentRunbook for each test."""
    return IncidentRunbook()


class TestIncidentOpening:
    def test_open_incident_creates_incident(self, rb):
        incident = rb.open_incident("client_a", "Test incident", severity="P2")
        assert incident.incident_id is not None

    def test_open_incident_sets_severity(self, rb):
        incident = rb.open_incident("client_a", "Test", severity="P1")
        assert incident.severity == IncidentSeverity.P1

    def test_open_incident_initial_status_open(self, rb):
        incident = rb.open_incident("client_a", "Test", severity="P2")
        assert incident.status == IncidentStatus.OPEN

    def test_open_incident_invalid_severity_raises(self, rb):
        with pytest.raises(ValueError):
            rb.open_incident("client_a", "Test", severity="P0")

    def test_open_incident_sets_client_id(self, rb):
        incident = rb.open_incident("client_a", "Test", severity="P2")
        assert incident.client_id == "client_a"

    def test_open_incident_adds_timeline_event(self, rb):
        incident = rb.open_incident("client_a", "Test", severity="P2")
        assert len(incident.timeline) >= 1
        assert incident.timeline[0].event_type == "INCIDENT_OPENED"

    def test_open_p1_gets_page_escalation(self, rb):
        incident = rb.open_incident("client_b", "Outage", severity="P1")
        assert incident.escalation_level == EscalationLevel.PAGE_ONCALL

    def test_open_incident_with_affected_services(self, rb):
        incident = rb.open_incident(
            "client_a", "Svc down", severity="P2",
            affected_services=["api", "db"]
        )
        assert "api" in incident.affected_services


class TestRunbookSteps:
    def test_add_step_appends_to_incident(self, rb):
        inc = rb.open_incident("client_a", "EKS node unhealthy", severity="P2")
        step = rb.add_step(inc.incident_id, "Check CloudWatch")
        assert step in inc.steps

    def test_add_step_initial_status_pending(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        step = rb.add_step(inc.incident_id, "Check metrics")
        assert step.status == StepStatus.PENDING

    def test_start_step_updates_status(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        step = rb.add_step(inc.incident_id, "Diagnose")
        rb.start_step(inc.incident_id, step.step_id)
        assert step.status == StepStatus.IN_PROGRESS

    def test_start_step_sets_started_at(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        step = rb.add_step(inc.incident_id, "Diagnose")
        rb.start_step(inc.incident_id, step.step_id)
        assert step.started_at is not None

    def test_complete_step_updates_status(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        step = rb.add_step(inc.incident_id, "Fix node")
        rb.start_step(inc.incident_id, step.step_id)
        rb.complete_step(inc.incident_id, step.step_id, notes="Drained and replaced")
        assert step.status == StepStatus.COMPLETED

    def test_fail_step_updates_status(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        step = rb.add_step(inc.incident_id, "Rollback")
        rb.fail_step(inc.incident_id, step.step_id, reason="Rollback script error")
        assert step.status == StepStatus.FAILED

    def test_start_unknown_step_raises(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        with pytest.raises(KeyError):
            rb.start_step(inc.incident_id, "nonexistent-step")

    def test_complete_step_stores_notes(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        step = rb.add_step(inc.incident_id, "Scale up")
        rb.complete_step(inc.incident_id, step.step_id, notes="Scaled to 10 replicas")
        assert "10 replicas" in step.notes


class TestIncidentLifecycle:
    def test_mitigate_incident(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        rb.mitigate_incident(inc.incident_id, "Traffic rerouted to healthy nodes")
        assert inc.status == IncidentStatus.MITIGATED

    def test_mitigate_sets_timestamp(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        rb.mitigate_incident(inc.incident_id)
        assert inc.mitigated_at is not None

    def test_resolve_incident(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        rb.resolve_incident(inc.incident_id, root_cause="Node disk pressure")
        assert inc.status == IncidentStatus.RESOLVED

    def test_resolve_sets_root_cause(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        rb.resolve_incident(inc.incident_id, root_cause="Memory leak in v2.3.1")
        assert "Memory leak" in inc.root_cause

    def test_resolved_incident_not_open(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        rb.resolve_incident(inc.incident_id)
        assert not inc.is_open

    def test_escalate_incident(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        rb.escalate(inc.incident_id, "page_manager", reason="P2 exceeding SLA")
        assert inc.escalation_level == EscalationLevel.PAGE_MANAGER

    def test_escalate_invalid_level_raises(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        with pytest.raises(ValueError):
            rb.escalate(inc.incident_id, "warp_speed")


class TestSLAAndMTTR:
    def test_sla_not_breached_immediate(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        assert not rb.check_sla_breach(inc.incident_id)

    def test_calculate_mttr_no_incidents(self, rb):
        metrics = rb.calculate_mttr("new_client")
        assert metrics.total_incidents == 0
        assert metrics.avg_mttr_minutes == 0.0

    def test_calculate_mttr_with_resolved(self, rb):
        incident = rb.open_incident("client_a", "Test", severity="P2")
        rb.resolve_incident(incident.incident_id, root_cause="Test")
        metrics = rb.calculate_mttr("client_a")
        assert metrics.total_incidents == 1

    def test_sla_compliance_100_pct(self, rb):
        incident = rb.open_incident("client_z", "Quick fix", severity="P3")
        rb.resolve_incident(incident.incident_id)
        metrics = rb.calculate_mttr("client_z")
        assert metrics.sla_compliance_pct == 100.0


class TestPostMortem:
    def test_postmortem_has_required_fields(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        rb.resolve_incident(inc.incident_id, root_cause="DNS misconfiguration")
        pm = rb.generate_postmortem(inc.incident_id)
        for key in ["incident_id", "title", "severity", "root_cause", "recommendations"]:
            assert key in pm

    def test_postmortem_recommendations_list(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        rb.resolve_incident(inc.incident_id)
        pm = rb.generate_postmortem(inc.incident_id)
        assert isinstance(pm["recommendations"], list)
        assert len(pm["recommendations"]) > 0

    def test_postmortem_timeline_count(self, rb):
        inc = rb.open_incident("client_a", "Test", severity="P2")
        step = rb.add_step(inc.incident_id, "Debug")
        rb.complete_step(inc.incident_id, step.step_id)
        rb.resolve_incident(inc.incident_id)
        pm = rb.generate_postmortem(inc.incident_id)
        assert pm["timeline_events"] >= 2

    def test_get_open_incidents(self, rb):
        rb.open_incident("client_x", "Incident 1", severity="P2")
        rb.open_incident("client_x", "Incident 2", severity="P3")
        open_list = rb.get_open_incidents("client_x")
        assert len(open_list) == 2
