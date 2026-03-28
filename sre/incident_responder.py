"""
Incident Responder — Automated incident management and runbook execution engine.

Features:
- Incident lifecycle management (detection -> triage -> resolve -> post-mortem)
- Runbook registration and automated execution
- MTTR tracking and reporting
- Escalation policy management
- Post-mortem template generation

Usage:
    responder = IncidentResponder()
    responder.register_runbook("high_cpu", steps=["scale_up_nodes", "check_hpa"])
    incident = responder.create_incident("client_a", "HighCPU", severity="P1")
    responder.execute_runbook(incident.incident_id, "high_cpu")
    responder.resolve_incident(incident.incident_id)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Dict, List, Optional


class Severity(Enum):
    P1 = "P1"  # Critical — immediate response
    P2 = "P2"  # High — 30 min response
    P3 = "P3"  # Medium — 4 hour response
    P4 = "P4"  # Low — next business day


class IncidentStatus(Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


class EscalationLevel(Enum):
    L1 = "L1"  # On-call engineer
    L2 = "L2"  # Senior engineer / tech lead
    L3 = "L3"  # Engineering manager
    L4 = "L4"  # VP Engineering / CTO


RESPONSE_TARGETS: Dict[str, int] = {
    "P1": 5,    # 5 minutes
    "P2": 30,   # 30 minutes
    "P3": 240,  # 4 hours
    "P4": 480,  # next business day (8h)
}

RESOLUTION_TARGETS: Dict[str, int] = {
    "P1": 60,    # 1 hour
    "P2": 240,   # 4 hours
    "P3": 1440,  # 24 hours
    "P4": 4320,  # 3 days
}


@dataclass
class RunbookStep:
    step_id: str
    description: str
    action_type: str  # "kubectl", "terraform", "script", "manual"
    command: Optional[str] = None
    automated: bool = False


@dataclass
class Runbook:
    runbook_id: str
    name: str
    description: str
    applicable_alerts: List[str]
    steps: List[RunbookStep]
    created_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def automated_step_count(self) -> int:
        return sum(1 for s in self.steps if s.automated)

    @property
    def total_step_count(self) -> int:
        return len(self.steps)


@dataclass
class RunbookExecution:
    execution_id: str
    runbook_id: str
    incident_id: str
    steps_completed: int
    steps_total: int
    status: str  # running, completed, failed
    started_at: datetime = field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None

    @property
    def completion_pct(self) -> float:
        if self.steps_total == 0:
            return 0.0
        return (self.steps_completed / self.steps_total) * 100


@dataclass
class Incident:
    incident_id: str
    client_id: str
    alert_name: str
    severity: Severity
    status: IncidentStatus
    description: str
    escalation_level: EscalationLevel = EscalationLevel.L1
    created_at: datetime = field(default_factory=datetime.utcnow)
    acknowledged_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    runbook_executions: List[str] = field(default_factory=list)
    labels: Dict = field(default_factory=dict)

    @property
    def time_to_acknowledge_minutes(self) -> Optional[float]:
        if self.acknowledged_at:
            return (self.acknowledged_at - self.created_at).total_seconds() / 60
        return None

    @property
    def time_to_resolve_minutes(self) -> Optional[float]:
        if self.resolved_at:
            return (self.resolved_at - self.created_at).total_seconds() / 60
        return None

    @property
    def is_sla_breached(self) -> bool:
        if self.resolved_at is None:
            elapsed = (datetime.utcnow() - self.created_at).total_seconds() / 60
        else:
            elapsed = self.time_to_resolve_minutes or 0
        target = RESOLUTION_TARGETS.get(self.severity.value, 1440)
        return elapsed > target

    @property
    def response_sla_met(self) -> bool:
        if self.acknowledged_at is None:
            return False
        tta = self.time_to_acknowledge_minutes or 0
        target = RESPONSE_TARGETS.get(self.severity.value, 30)
        return tta <= target


@dataclass
class PostMortem:
    incident_id: str
    client_id: str
    summary: str
    timeline: List[Dict]
    root_cause: str
    contributing_factors: List[str]
    impact: str
    action_items: List[str]
    generated_at: datetime = field(default_factory=datetime.utcnow)


class IncidentResponder:
    """
    Automated incident management system for multi-client SRE platform.
    """

    def __init__(self):
        self._incidents: Dict[str, Incident] = {}
        self._runbooks: Dict[str, Runbook] = {}
        self._executions: Dict[str, RunbookExecution] = {}
        self._incident_counter = 0
        self._exec_counter = 0

    def register_runbook(
        self,
        runbook_id: str,
        name: str,
        steps: List[str],
        description: str = "",
        applicable_alerts: Optional[List[str]] = None,
        automated: bool = False,
    ) -> Runbook:
        if runbook_id in self._runbooks:
            raise ValueError(f"Runbook '{runbook_id}' already registered")
        runbook_steps = [
            RunbookStep(
                step_id=f"{runbook_id}-step-{i+1}",
                description=step,
                action_type="manual" if not automated else "script",
                automated=automated,
            )
            for i, step in enumerate(steps)
        ]
        runbook = Runbook(
            runbook_id=runbook_id,
            name=name,
            description=description,
            applicable_alerts=applicable_alerts or [],
            steps=runbook_steps,
        )
        self._runbooks[runbook_id] = runbook
        return runbook

    def get_runbook(self, runbook_id: str) -> Runbook:
        if runbook_id not in self._runbooks:
            raise KeyError(f"Runbook '{runbook_id}' not found")
        return self._runbooks[runbook_id]

    def create_incident(
        self,
        client_id: str,
        alert_name: str,
        severity: str = "P2",
        description: str = "",
        labels: Optional[Dict] = None,
    ) -> Incident:
        try:
            sev = Severity(severity)
        except ValueError:
            sev = Severity.P2

        self._incident_counter += 1
        incident_id = f"INC-{self._incident_counter:05d}"
        incident = Incident(
            incident_id=incident_id,
            client_id=client_id,
            alert_name=alert_name,
            severity=sev,
            status=IncidentStatus.OPEN,
            description=description,
            labels=labels or {},
        )
        self._incidents[incident_id] = incident
        return incident

    def acknowledge_incident(self, incident_id: str) -> Incident:
        incident = self._get_incident(incident_id)
        if incident.status != IncidentStatus.OPEN:
            raise ValueError(f"Incident {incident_id} is not OPEN (status: {incident.status.value})")
        incident.status = IncidentStatus.ACKNOWLEDGED
        incident.acknowledged_at = datetime.utcnow()
        return incident

    def start_investigation(self, incident_id: str) -> Incident:
        incident = self._get_incident(incident_id)
        if incident.status not in (IncidentStatus.OPEN, IncidentStatus.ACKNOWLEDGED):
            raise ValueError(f"Cannot start investigation for incident in state {incident.status.value}")
        incident.status = IncidentStatus.IN_PROGRESS
        if incident.acknowledged_at is None:
            incident.acknowledged_at = datetime.utcnow()
        return incident

    def resolve_incident(self, incident_id: str) -> Incident:
        incident = self._get_incident(incident_id)
        if incident.status == IncidentStatus.RESOLVED:
            raise ValueError(f"Incident {incident_id} already resolved")
        incident.status = IncidentStatus.RESOLVED
        incident.resolved_at = datetime.utcnow()
        if incident.acknowledged_at is None:
            incident.acknowledged_at = incident.resolved_at
        return incident

    def close_incident(self, incident_id: str) -> Incident:
        incident = self._get_incident(incident_id)
        if incident.status != IncidentStatus.RESOLVED:
            raise ValueError("Incident must be RESOLVED before closing")
        incident.status = IncidentStatus.CLOSED
        incident.closed_at = datetime.utcnow()
        return incident

    def escalate_incident(self, incident_id: str) -> Incident:
        incident = self._get_incident(incident_id)
        levels = list(EscalationLevel)
        current_idx = levels.index(incident.escalation_level)
        if current_idx < len(levels) - 1:
            incident.escalation_level = levels[current_idx + 1]
        return incident

    def execute_runbook(self, incident_id: str, runbook_id: str) -> RunbookExecution:
        incident = self._get_incident(incident_id)
        runbook = self.get_runbook(runbook_id)

        self._exec_counter += 1
        exec_id = f"EXEC-{self._exec_counter:04d}"
        execution = RunbookExecution(
            execution_id=exec_id,
            runbook_id=runbook_id,
            incident_id=incident_id,
            steps_completed=len(runbook.steps),  # Simulate all steps executed
            steps_total=len(runbook.steps),
            status="completed",
            completed_at=datetime.utcnow(),
        )
        self._executions[exec_id] = execution
        incident.runbook_executions.append(exec_id)
        return execution

    def generate_post_mortem(self, incident_id: str) -> PostMortem:
        incident = self._get_incident(incident_id)
        if incident.status not in (IncidentStatus.RESOLVED, IncidentStatus.CLOSED):
            raise ValueError("Post-mortem can only be generated for resolved/closed incidents")

        timeline = [
            {"time": incident.created_at.isoformat(), "event": "Incident detected / alert fired"},
        ]
        if incident.acknowledged_at:
            timeline.append({"time": incident.acknowledged_at.isoformat(), "event": "Incident acknowledged"})
        if incident.resolved_at:
            timeline.append({"time": incident.resolved_at.isoformat(), "event": "Incident resolved"})

        return PostMortem(
            incident_id=incident_id,
            client_id=incident.client_id,
            summary=f"Post-mortem for {incident.alert_name} ({incident.severity.value})",
            timeline=timeline,
            root_cause="To be filled in by on-call engineer",
            contributing_factors=["High load", "Insufficient capacity planning"],
            impact=f"Service degradation affecting {incident.client_id} clients",
            action_items=[
                "Add capacity buffer to prevent recurrence",
                "Update runbook with improved diagnostic steps",
                "Review SLO thresholds for earlier detection",
            ],
        )

    def get_mttr_minutes(self, client_id: Optional[str] = None) -> Optional[float]:
        """Calculate mean time to resolve for closed/resolved incidents."""
        incidents = list(self._incidents.values())
        if client_id:
            incidents = [i for i in incidents if i.client_id == client_id]
        resolved = [i for i in incidents if i.time_to_resolve_minutes is not None]
        if not resolved:
            return None
        return sum(i.time_to_resolve_minutes for i in resolved) / len(resolved)

    def get_open_incidents(self, client_id: Optional[str] = None) -> List[Incident]:
        incidents = list(self._incidents.values())
        if client_id:
            incidents = [i for i in incidents if i.client_id == client_id]
        return [i for i in incidents if i.status not in (IncidentStatus.RESOLVED, IncidentStatus.CLOSED)]

    def _get_incident(self, incident_id: str) -> Incident:
        if incident_id not in self._incidents:
            raise KeyError(f"Incident '{incident_id}' not found")
        return self._incidents[incident_id]

    def get_incident_summary(self, client_id: str) -> Dict:
        incidents = [i for i in self._incidents.values() if i.client_id == client_id]
        p1 = sum(1 for i in incidents if i.severity == Severity.P1)
        resolved = sum(1 for i in incidents if i.status in (IncidentStatus.RESOLVED, IncidentStatus.CLOSED))
        return {
            "client_id": client_id,
            "total_incidents": len(incidents),
            "p1_count": p1,
            "resolved_count": resolved,
            "open_count": len(incidents) - resolved,
            "mttr_minutes": self.get_mttr_minutes(client_id),
        }
