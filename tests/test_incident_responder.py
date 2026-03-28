"""Tests for Incident Responder — automated incident management engine."""
import pytest
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sre.incident_responder import (
    IncidentResponder, Severity, IncidentStatus, EscalationLevel
)


class TestRunbookManagement:
    def test_register_runbook_success(self, incident_responder):
        rb = incident_responder.get_runbook("eks_node_unhealthy")
        assert rb.runbook_id == "eks_node_unhealthy"

    def test_register_duplicate_runbook_raises(self, incident_responder):
        with pytest.raises(ValueError):
            incident_responder.register_runbook(
                "eks_node_unhealthy", name="Duplicate", steps=["step1"]
            )

    def test_get_nonexistent_runbook_raises(self, incident_responder):
        with pytest.raises(KeyError):
            incident_responder.get_runbook("nonexistent")

    def test_runbook_step_count(self, incident_responder):
        rb = incident_responder.get_runbook("eks_node_unhealthy")
        assert rb.total_step_count == 3


class TestIncidentLifecycle:
    def test_create_incident(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "HighCPU", severity="P2")
        assert inc.client_id == "client_a"
        assert inc.alert_name == "HighCPU"
        assert inc.severity == Severity.P2
        assert inc.status == IncidentStatus.OPEN

    def test_incident_id_assigned(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Alert", severity="P1")
        assert inc.incident_id.startswith("INC-")

    def test_acknowledge_incident(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Alert", severity="P2")
        acked = incident_responder.acknowledge_incident(inc.incident_id)
        assert acked.status == IncidentStatus.ACKNOWLEDGED
        assert acked.acknowledged_at is not None

    def test_acknowledge_non_open_raises(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Alert", severity="P2")
        incident_responder.acknowledge_incident(inc.incident_id)
        with pytest.raises(ValueError):
            incident_responder.acknowledge_incident(inc.incident_id)

    def test_start_investigation(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Alert", severity="P1")
        incident_responder.start_investigation(inc.incident_id)
        updated = incident_responder._get_incident(inc.incident_id)
        assert updated.status == IncidentStatus.IN_PROGRESS

    def test_resolve_incident(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Alert", severity="P2")
        incident_responder.acknowledge_incident(inc.incident_id)
        resolved = incident_responder.resolve_incident(inc.incident_id)
        assert resolved.status == IncidentStatus.RESOLVED
        assert resolved.resolved_at is not None

    def test_double_resolve_raises(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Alert", severity="P3")
        incident_responder.resolve_incident(inc.incident_id)
        with pytest.raises(ValueError):
            incident_responder.resolve_incident(inc.incident_id)

    def test_close_resolved_incident(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Alert", severity="P4")
        incident_responder.resolve_incident(inc.incident_id)
        closed = incident_responder.close_incident(inc.incident_id)
        assert closed.status == IncidentStatus.CLOSED

    def test_close_open_incident_raises(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Alert", severity="P2")
        with pytest.raises(ValueError):
            incident_responder.close_incident(inc.incident_id)

    def test_escalate_incident(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Alert", severity="P1")
        escalated = incident_responder.escalate_incident(inc.incident_id)
        assert escalated.escalation_level != EscalationLevel.L1


class TestRunbookExecution:
    def test_execute_runbook_success(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "NodeNotReady", severity="P2")
        execution = incident_responder.execute_runbook(inc.incident_id, "eks_node_unhealthy")
        assert execution.status == "completed"

    def test_execution_completion_pct(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "NodeNotReady", severity="P2")
        execution = incident_responder.execute_runbook(inc.incident_id, "eks_node_unhealthy")
        assert execution.completion_pct == 100.0

    def test_execution_recorded_on_incident(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "NodeNotReady", severity="P2")
        incident_responder.execute_runbook(inc.incident_id, "eks_node_unhealthy")
        assert len(inc.runbook_executions) == 1


class TestPostMortemAndMTTR:
    def test_generate_post_mortem(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Outage", severity="P1")
        incident_responder.resolve_incident(inc.incident_id)
        pm = incident_responder.generate_post_mortem(inc.incident_id)
        assert pm.incident_id == inc.incident_id
        assert len(pm.timeline) >= 2

    def test_post_mortem_on_open_incident_raises(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Outage", severity="P1")
        with pytest.raises(ValueError):
            incident_responder.generate_post_mortem(inc.incident_id)

    def test_mttr_calculated(self, incident_responder):
        inc = incident_responder.create_incident("client_a", "Outage", severity="P2")
        incident_responder.resolve_incident(inc.incident_id)
        mttr = incident_responder.get_mttr_minutes(client_id="client_a")
        assert mttr is not None
        assert mttr >= 0

    def test_get_open_incidents(self, incident_responder):
        incident_responder.create_incident("client_a", "Alert1", severity="P3")
        incident_responder.create_incident("client_a", "Alert2", severity="P4")
        open_inc = incident_responder.get_open_incidents(client_id="client_a")
        assert len(open_inc) == 2

    def test_incident_summary(self, incident_responder):
        incident_responder.create_incident("client_a", "A1", severity="P1")
        incident_responder.create_incident("client_a", "A2", severity="P2")
        summary = incident_responder.get_incident_summary("client_a")
        assert summary["total_incidents"] == 2
        assert summary["p1_count"] == 1
