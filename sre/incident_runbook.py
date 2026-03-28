"""
Incident Runbook Automation — Automated incident response and MTTR tracking.

Features:
- Structured runbook step execution with audit trail
- MTTR calculation and SLO impact reporting
- Escalation matrix: auto-resolve → notify-oncall → page-manager
- Post-mortem template generation from incident timeline
- Multi-client incident tracking

Usage:
    runbook = IncidentRunbook()
    incident = runbook.open_incident("client_a", "EKS node group unhealthy", severity="P1")
    runbook.add_step(incident.incident_id, "Check CloudWatch metrics")
    runbook.resolve_incident(incident.incident_id)
    report = runbook.generate_postmortem(incident.incident_id)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Dict, List, Optional


class IncidentSeverity(Enum):
    P1 = "P1"  # Critical — SLO breach imminent or in progress
    P2 = "P2"  # High — degraded performance affecting users
    P3 = "P3"  # Medium — partial impact, workaround available
    P4 = "P4"  # Low — minor issue, no user impact


class IncidentStatus(Enum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"
    POSTMORTEM = "postmortem"


class StepStatus(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"


class EscalationLevel(Enum):
    AUTO_RESOLVE = "auto_resolve"
    NOTIFY_ONCALL = "notify_oncall"
    PAGE_ONCALL = "page_oncall"
    PAGE_MANAGER = "page_manager"
    EXEC_ESCALATION = "exec_escalation"


@dataclass
class RunbookStep:
    step_id: str
    title: str
    description: str
    status: StepStatus = StepStatus.PENDING
    assigned_to: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    notes: str = ""
    automated: bool = False

    @property
    def duration_minutes(self) -> Optional[float]:
        if self.started_at and self.completed_at:
            return (self.completed_at - self.started_at).total_seconds() / 60
        return None


@dataclass
class TimelineEvent:
    timestamp: datetime
    event_type: str
    description: str
    actor: str = "system"


@dataclass
class Incident:
    incident_id: str
    client_id: str
    title: str
    severity: IncidentSeverity
    status: IncidentStatus
    description: str
    affected_services: List[str]
    opened_at: datetime = field(default_factory=datetime.utcnow)
    mitigated_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    steps: List[RunbookStep] = field(default_factory=list)
    timeline: List[TimelineEvent] = field(default_factory=list)
    assigned_to: Optional[str] = None
    escalation_level: EscalationLevel = EscalationLevel.NOTIFY_ONCALL
    root_cause: str = ""
    impact_summary: str = ""

    @property
    def time_to_mitigate_minutes(self) -> Optional[float]:
        if self.mitigated_at:
            return (self.mitigated_at - self.opened_at).total_seconds() / 60
        return None

    @property
    def time_to_resolve_minutes(self) -> Optional[float]:
        if self.resolved_at:
            return (self.resolved_at - self.opened_at).total_seconds() / 60
        return None

    @property
    def is_open(self) -> bool:
        return self.status not in (IncidentStatus.RESOLVED, IncidentStatus.POSTMORTEM)

    @property
    def completed_steps(self) -> List[RunbookStep]:
        return [s for s in self.steps if s.status == StepStatus.COMPLETED]

    @property
    def pending_steps(self) -> List[RunbookStep]:
        return [s for s in self.steps if s.status == StepStatus.PENDING]


@dataclass
class MTTRMetrics:
    client_id: str
    total_incidents: int
    p1_incidents: int
    p2_incidents: int
    avg_mttr_minutes: float
    p1_avg_mttr_minutes: float
    p90_mttr_minutes: float
    incidents_within_sla: int
    sla_compliance_pct: float
    calculated_at: datetime = field(default_factory=datetime.utcnow)


# SLA targets by severity (minutes to resolve)
SLA_TARGETS: Dict[str, int] = {
    "P1": 60,    # 1 hour
    "P2": 240,   # 4 hours
    "P3": 1440,  # 24 hours
    "P4": 4320,  # 72 hours
}

# Default escalation based on severity
SEVERITY_ESCALATION: Dict[str, EscalationLevel] = {
    "P1": EscalationLevel.PAGE_ONCALL,
    "P2": EscalationLevel.NOTIFY_ONCALL,
    "P3": EscalationLevel.NOTIFY_ONCALL,
    "P4": EscalationLevel.AUTO_RESOLVE,
}


class IncidentRunbook:
    """
    Manages incident lifecycle with runbook automation, escalation,
    and MTTR tracking across multiple clients.
    """

    def __init__(self):
        self._incidents: Dict[str, Incident] = {}
        self._client_incidents: Dict[str, List[str]] = {}
        self._incident_counter = 0
        self._step_counter = 0

    def open_incident(
        self,
        client_id: str,
        title: str,
        severity: str = "P2",
        description: str = "",
        affected_services: Optional[List[str]] = None,
        assigned_to: Optional[str] = None,
    ) -> Incident:
        """Open a new incident."""
        try:
            sev = IncidentSeverity(severity)
        except ValueError:
            raise ValueError(f"Invalid severity '{severity}'. Must be P1, P2, P3, or P4.")

        self._incident_counter += 1
        incident_id = f"INC-{self._incident_counter:04d}-{client_id.upper()}"

        incident = Incident(
            incident_id=incident_id,
            client_id=client_id,
            title=title,
            severity=sev,
            status=IncidentStatus.OPEN,
            description=description,
            affected_services=affected_services or [],
            assigned_to=assigned_to,
            escalation_level=SEVERITY_ESCALATION.get(severity, EscalationLevel.NOTIFY_ONCALL),
        )

        incident.timeline.append(TimelineEvent(
            timestamp=incident.opened_at,
            event_type="INCIDENT_OPENED",
            description=f"Incident opened: {title} [{severity}]",
        ))

        self._incidents[incident_id] = incident
        if client_id not in self._client_incidents:
            self._client_incidents[client_id] = []
        self._client_incidents[client_id].append(incident_id)

        return incident

    def get_incident(self, incident_id: str) -> Incident:
        if incident_id not in self._incidents:
            raise KeyError(f"Incident '{incident_id}' not found")
        return self._incidents[incident_id]

    def add_step(
        self,
        incident_id: str,
        title: str,
        description: str = "",
        automated: bool = False,
        assigned_to: Optional[str] = None,
    ) -> RunbookStep:
        """Add a runbook step to an incident."""
        incident = self.get_incident(incident_id)
        self._step_counter += 1
        step = RunbookStep(
            step_id=f"step-{self._step_counter:04d}",
            title=title,
            description=description,
            automated=automated,
            assigned_to=assigned_to,
        )
        incident.steps.append(step)
        return step

    def start_step(self, incident_id: str, step_id: str) -> RunbookStep:
        """Mark a runbook step as in progress."""
        incident = self.get_incident(incident_id)
        for step in incident.steps:
            if step.step_id == step_id:
                step.status = StepStatus.IN_PROGRESS
                step.started_at = datetime.utcnow()
                incident.status = IncidentStatus.INVESTIGATING
                incident.timeline.append(TimelineEvent(
                    timestamp=step.started_at,
                    event_type="STEP_STARTED",
                    description=f"Started: {step.title}",
                ))
                return step
        raise KeyError(f"Step '{step_id}' not found in incident '{incident_id}'")

    def complete_step(
        self, incident_id: str, step_id: str, notes: str = ""
    ) -> RunbookStep:
        """Mark a runbook step as completed."""
        incident = self.get_incident(incident_id)
        for step in incident.steps:
            if step.step_id == step_id:
                step.status = StepStatus.COMPLETED
                step.completed_at = datetime.utcnow()
                step.notes = notes
                if not step.started_at:
                    step.started_at = step.completed_at
                incident.timeline.append(TimelineEvent(
                    timestamp=step.completed_at,
                    event_type="STEP_COMPLETED",
                    description=f"Completed: {step.title}. Notes: {notes or 'none'}",
                ))
                return step
        raise KeyError(f"Step '{step_id}' not found in incident '{incident_id}'")

    def fail_step(self, incident_id: str, step_id: str, reason: str = "") -> RunbookStep:
        """Mark a runbook step as failed."""
        incident = self.get_incident(incident_id)
        for step in incident.steps:
            if step.step_id == step_id:
                step.status = StepStatus.FAILED
                step.completed_at = datetime.utcnow()
                step.notes = f"FAILED: {reason}"
                incident.timeline.append(TimelineEvent(
                    timestamp=step.completed_at,
                    event_type="STEP_FAILED",
                    description=f"Failed: {step.title}. Reason: {reason}",
                ))
                return step
        raise KeyError(f"Step '{step_id}' not found")

    def mitigate_incident(
        self, incident_id: str, impact_summary: str = ""
    ) -> Incident:
        """Mark incident as mitigated (user-facing impact resolved)."""
        incident = self.get_incident(incident_id)
        incident.status = IncidentStatus.MITIGATED
        incident.mitigated_at = datetime.utcnow()
        incident.impact_summary = impact_summary
        incident.timeline.append(TimelineEvent(
            timestamp=incident.mitigated_at,
            event_type="INCIDENT_MITIGATED",
            description=f"Incident mitigated. TTM: {incident.time_to_mitigate_minutes:.1f}m",
        ))
        return incident

    def resolve_incident(
        self, incident_id: str, root_cause: str = ""
    ) -> Incident:
        """Mark incident as fully resolved."""
        incident = self.get_incident(incident_id)
        incident.status = IncidentStatus.RESOLVED
        incident.resolved_at = datetime.utcnow()
        incident.root_cause = root_cause
        if not incident.mitigated_at:
            incident.mitigated_at = incident.resolved_at
        incident.timeline.append(TimelineEvent(
            timestamp=incident.resolved_at,
            event_type="INCIDENT_RESOLVED",
            description=f"Incident resolved. TTR: {incident.time_to_resolve_minutes:.1f}m. Root cause: {root_cause or 'TBD'}",
        ))
        return incident

    def escalate(
        self, incident_id: str, to_level: str, reason: str = ""
    ) -> Incident:
        """Escalate incident to a higher escalation level."""
        incident = self.get_incident(incident_id)
        try:
            new_level = EscalationLevel(to_level)
        except ValueError:
            raise ValueError(f"Invalid escalation level: {to_level}")

        incident.escalation_level = new_level
        incident.timeline.append(TimelineEvent(
            timestamp=datetime.utcnow(),
            event_type="ESCALATION",
            description=f"Escalated to {to_level}. Reason: {reason or 'manual escalation'}",
        ))
        return incident

    def check_sla_breach(self, incident_id: str) -> bool:
        """Check if the incident has breached its SLA target."""
        incident = self.get_incident(incident_id)
        sla_minutes = SLA_TARGETS.get(incident.severity.value, 240)
        elapsed = (datetime.utcnow() - incident.opened_at).total_seconds() / 60

        if incident.resolved_at:
            elapsed = incident.time_to_resolve_minutes or elapsed

        return elapsed > sla_minutes

    def get_open_incidents(self, client_id: str) -> List[Incident]:
        """Get all open incidents for a client."""
        ids = self._client_incidents.get(client_id, [])
        return [self._incidents[i] for i in ids if self._incidents[i].is_open]

    def get_all_incidents(self, client_id: str) -> List[Incident]:
        ids = self._client_incidents.get(client_id, [])
        return [self._incidents[i] for i in ids]

    def calculate_mttr(self, client_id: str) -> MTTRMetrics:
        """Calculate MTTR metrics across all resolved incidents for a client."""
        incidents = self.get_all_incidents(client_id)
        resolved = [i for i in incidents if i.resolved_at is not None]

        if not resolved:
            return MTTRMetrics(
                client_id=client_id,
                total_incidents=0, p1_incidents=0, p2_incidents=0,
                avg_mttr_minutes=0.0, p1_avg_mttr_minutes=0.0,
                p90_mttr_minutes=0.0, incidents_within_sla=0,
                sla_compliance_pct=0.0,
            )

        all_mttr = sorted([i.time_to_resolve_minutes or 0 for i in resolved])
        avg_mttr = sum(all_mttr) / len(all_mttr)
        p90_idx = max(0, int(len(all_mttr) * 0.9) - 1)
        p90_mttr = all_mttr[p90_idx] if all_mttr else 0.0

        p1_incidents = [i for i in resolved if i.severity == IncidentSeverity.P1]
        p2_incidents = [i for i in resolved if i.severity == IncidentSeverity.P2]
        p1_avg = sum(i.time_to_resolve_minutes or 0 for i in p1_incidents) / len(p1_incidents) \
            if p1_incidents else 0.0

        within_sla = sum(
            1 for i in resolved
            if (i.time_to_resolve_minutes or 999999) <= SLA_TARGETS.get(i.severity.value, 240)
        )
        sla_pct = (within_sla / len(resolved) * 100) if resolved else 0.0

        return MTTRMetrics(
            client_id=client_id,
            total_incidents=len(incidents),
            p1_incidents=len(p1_incidents),
            p2_incidents=len(p2_incidents),
            avg_mttr_minutes=round(avg_mttr, 1),
            p1_avg_mttr_minutes=round(p1_avg, 1),
            p90_mttr_minutes=round(p90_mttr, 1),
            incidents_within_sla=within_sla,
            sla_compliance_pct=round(sla_pct, 1),
        )

    def generate_postmortem(self, incident_id: str) -> Dict:
        """Generate a post-mortem template from the incident timeline."""
        incident = self.get_incident(incident_id)
        sla_minutes = SLA_TARGETS.get(incident.severity.value, 240)
        sla_breached = self.check_sla_breach(incident_id)

        return {
            "incident_id": incident.incident_id,
            "client_id": incident.client_id,
            "title": incident.title,
            "severity": incident.severity.value,
            "status": incident.status.value,
            "opened_at": incident.opened_at.isoformat(),
            "mitigated_at": incident.mitigated_at.isoformat() if incident.mitigated_at else None,
            "resolved_at": incident.resolved_at.isoformat() if incident.resolved_at else None,
            "time_to_mitigate_minutes": incident.time_to_mitigate_minutes,
            "time_to_resolve_minutes": incident.time_to_resolve_minutes,
            "sla_target_minutes": sla_minutes,
            "sla_breached": sla_breached,
            "root_cause": incident.root_cause or "To be determined",
            "impact_summary": incident.impact_summary,
            "affected_services": incident.affected_services,
            "total_steps": len(incident.steps),
            "completed_steps": len(incident.completed_steps),
            "failed_steps": sum(1 for s in incident.steps if s.status == StepStatus.FAILED),
            "timeline_events": len(incident.timeline),
            "escalation_level": incident.escalation_level.value,
            "assigned_to": incident.assigned_to,
            "recommendations": [
                "Identify contributing factors and systemic issues.",
                "Review and update runbook based on this incident's learnings.",
                "Add missing monitoring alerts to detect this earlier.",
                "Schedule 30-day follow-up to verify action items are closed.",
            ],
        }
