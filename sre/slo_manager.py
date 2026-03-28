"""
SLO Manager — Multi-window burn-rate alerting engine for multi-client SRE platform.

Implements Google SRE Book burn-rate alerting model:
- Multi-window burn rate (1h, 6h, 24h, 72h)
- Error budget tracking per client
- Automated alert generation and escalation
- Historical SLO trend analysis

Usage:
    manager = SLOManager()
    manager.register_client("client_a", target_availability=0.999)
    result = manager.calculate_burn_rate("client_a", error_rate=0.002, window_hours=1)
    alerts = manager.get_active_alerts("client_a")
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Dict, List, Optional, Tuple


class AlertSeverity(Enum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


class AlertStatus(Enum):
    FIRING = "firing"
    RESOLVED = "resolved"
    PENDING = "pending"


@dataclass
class SLOTarget:
    client_id: str
    target_availability: float  # e.g. 0.999 for 99.9%
    window_days: int = 30
    created_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def error_budget_fraction(self) -> float:
        return 1.0 - self.target_availability

    @property
    def error_budget_minutes(self) -> float:
        return self.window_days * 24 * 60 * self.error_budget_fraction

    @property
    def target_str(self) -> str:
        return f"{self.target_availability * 100:.3f}%"


@dataclass
class BurnRateResult:
    client_id: str
    window_hours: int
    error_rate: float
    burn_rate: float
    is_alerting: bool
    severity: AlertSeverity
    time_to_exhaustion_hours: Optional[float]
    budget_consumed_pct: float
    computed_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class SLOAlert:
    alert_id: str
    client_id: str
    severity: AlertSeverity
    status: AlertStatus
    message: str
    burn_rate: float
    window_hours: int
    created_at: datetime = field(default_factory=datetime.utcnow)
    resolved_at: Optional[datetime] = None

    @property
    def age_minutes(self) -> float:
        end = self.resolved_at or datetime.utcnow()
        return (end - self.created_at).total_seconds() / 60


@dataclass
class ErrorBudgetSnapshot:
    client_id: str
    total_budget_minutes: float
    consumed_minutes: float
    remaining_minutes: float
    consumed_pct: float
    remaining_pct: float
    snapshot_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def is_exhausted(self) -> bool:
        return self.remaining_pct <= 0.0

    @property
    def status(self) -> str:
        if self.remaining_pct >= 50:
            return "HEALTHY"
        elif self.remaining_pct >= 20:
            return "WARNING"
        elif self.remaining_pct > 0:
            return "CRITICAL"
        return "EXHAUSTED"


# Burn-rate thresholds from Google SRE Book (Table 5-1)
BURN_RATE_THRESHOLDS: List[Tuple[int, float, AlertSeverity]] = [
    (1, 14.4, AlertSeverity.CRITICAL),   # 1h window, 14.4x burn → page immediately
    (6, 6.0, AlertSeverity.CRITICAL),    # 6h window, 6x burn → page
    (24, 3.0, AlertSeverity.WARNING),    # 24h window, 3x burn → ticket
    (72, 1.0, AlertSeverity.INFO),       # 72h window, 1x burn → trend alert
]


class SLOManager:
    """
    Manages SLO tracking and burn-rate alerting for multiple clients.

    Implements multi-window burn-rate alerting per Google SRE Book.
    """

    def __init__(self):
        self._clients: Dict[str, SLOTarget] = {}
        self._alerts: Dict[str, List[SLOAlert]] = {}
        self._budget_history: Dict[str, List[ErrorBudgetSnapshot]] = {}
        self._alert_counter = 0

    def register_client(
        self,
        client_id: str,
        target_availability: float = 0.999,
        window_days: int = 30,
    ) -> SLOTarget:
        if not 0 < target_availability < 1:
            raise ValueError(f"target_availability must be between 0 and 1, got {target_availability}")
        if window_days < 1:
            raise ValueError(f"window_days must be >= 1, got {window_days}")
        slo = SLOTarget(
            client_id=client_id,
            target_availability=target_availability,
            window_days=window_days,
        )
        self._clients[client_id] = slo
        self._alerts[client_id] = []
        self._budget_history[client_id] = []
        return slo

    def get_client(self, client_id: str) -> SLOTarget:
        if client_id not in self._clients:
            raise KeyError(f"Client '{client_id}' not registered")
        return self._clients[client_id]

    def list_clients(self) -> List[str]:
        return list(self._clients.keys())

    def calculate_burn_rate(
        self,
        client_id: str,
        error_rate: float,
        window_hours: int = 1,
    ) -> BurnRateResult:
        """
        Calculate error budget burn rate for a given error rate and time window.

        burn_rate = observed_error_rate / allowed_error_rate_per_window

        A burn rate of 1.0 means the SLO will be exactly met.
        A burn rate of 14.4 means the entire monthly budget will be consumed in 50 minutes.
        """
        slo = self.get_client(client_id)

        if error_rate < 0 or error_rate > 1:
            raise ValueError(f"error_rate must be between 0 and 1, got {error_rate}")
        if window_hours <= 0:
            raise ValueError(f"window_hours must be > 0, got {window_hours}")

        # Allowed error rate per window to stay on budget
        # If budget = 0.1% over 30 days, per-hour allowed = 0.1% * (1h / 720h) ≈ proportional
        allowed_error_rate = slo.error_budget_fraction  # per-second rate is same fraction

        if allowed_error_rate == 0:
            burn_rate = float('inf') if error_rate > 0 else 0.0
        else:
            burn_rate = error_rate / allowed_error_rate

        # Time to budget exhaustion at current burn rate
        if burn_rate > 0:
            budget_hours = slo.window_days * 24
            time_to_exhaustion_hours = budget_hours / burn_rate
        else:
            time_to_exhaustion_hours = None

        # Determine if this window is alerting and at what severity
        is_alerting = False
        severity = AlertSeverity.INFO
        for thresh_window, thresh_rate, thresh_severity in BURN_RATE_THRESHOLDS:
            if window_hours == thresh_window and burn_rate >= thresh_rate:
                is_alerting = True
                severity = thresh_severity
                break

        # Calculate budget consumed in this window period
        window_error_minutes = error_rate * window_hours * 60
        budget_consumed_pct = min(
            (window_error_minutes / slo.error_budget_minutes) * 100, 100.0
        ) if slo.error_budget_minutes > 0 else 100.0

        return BurnRateResult(
            client_id=client_id,
            window_hours=window_hours,
            error_rate=error_rate,
            burn_rate=burn_rate,
            is_alerting=is_alerting,
            severity=severity,
            time_to_exhaustion_hours=time_to_exhaustion_hours,
            budget_consumed_pct=budget_consumed_pct,
        )

    def evaluate_all_windows(
        self, client_id: str, error_rate: float
    ) -> List[BurnRateResult]:
        """Evaluate burn rate across all standard SLO windows."""
        results = []
        for window_hours, _, _ in BURN_RATE_THRESHOLDS:
            result = self.calculate_burn_rate(client_id, error_rate, window_hours)
            results.append(result)
        return results

    def fire_alert(
        self,
        client_id: str,
        burn_result: BurnRateResult,
    ) -> SLOAlert:
        """Fire an SLO alert for a client based on a burn rate result."""
        self._alert_counter += 1
        alert_id = f"slo-{client_id}-{self._alert_counter:04d}"
        slo = self.get_client(client_id)

        message = (
            f"SLO burn rate alert for {client_id}: "
            f"{burn_result.burn_rate:.1f}x burn rate over {burn_result.window_hours}h window. "
            f"Current error rate: {burn_result.error_rate*100:.3f}%. "
            f"SLO target: {slo.target_str}. "
            f"Time to budget exhaustion: "
            f"{burn_result.time_to_exhaustion_hours:.1f}h"
            if burn_result.time_to_exhaustion_hours else "N/A"
        )

        alert = SLOAlert(
            alert_id=alert_id,
            client_id=client_id,
            severity=burn_result.severity,
            status=AlertStatus.FIRING,
            message=message,
            burn_rate=burn_result.burn_rate,
            window_hours=burn_result.window_hours,
        )
        self._alerts[client_id].append(alert)
        return alert

    def resolve_alert(self, alert_id: str) -> Optional[SLOAlert]:
        """Mark an alert as resolved."""
        for alerts in self._alerts.values():
            for alert in alerts:
                if alert.alert_id == alert_id:
                    alert.status = AlertStatus.RESOLVED
                    alert.resolved_at = datetime.utcnow()
                    return alert
        return None

    def get_active_alerts(self, client_id: str) -> List[SLOAlert]:
        """Get all firing alerts for a client."""
        return [
            a for a in self._alerts.get(client_id, [])
            if a.status == AlertStatus.FIRING
        ]

    def get_all_alerts(self, client_id: str) -> List[SLOAlert]:
        return self._alerts.get(client_id, [])

    def record_budget_snapshot(
        self,
        client_id: str,
        consumed_minutes: float,
    ) -> ErrorBudgetSnapshot:
        """Record an error budget consumption snapshot."""
        slo = self.get_client(client_id)
        remaining = max(slo.error_budget_minutes - consumed_minutes, 0.0)
        consumed_pct = min((consumed_minutes / slo.error_budget_minutes * 100), 100.0) \
            if slo.error_budget_minutes > 0 else 100.0
        remaining_pct = max(100.0 - consumed_pct, 0.0)

        snapshot = ErrorBudgetSnapshot(
            client_id=client_id,
            total_budget_minutes=slo.error_budget_minutes,
            consumed_minutes=consumed_minutes,
            remaining_minutes=remaining,
            consumed_pct=consumed_pct,
            remaining_pct=remaining_pct,
        )
        self._budget_history[client_id].append(snapshot)
        return snapshot

    def get_budget_trend(self, client_id: str) -> List[ErrorBudgetSnapshot]:
        """Get historical budget snapshots for trend analysis."""
        return self._budget_history.get(client_id, [])

    def get_slo_summary(self, client_id: str) -> Dict:
        """Get a comprehensive SLO summary for a client."""
        slo = self.get_client(client_id)
        active_alerts = self.get_active_alerts(client_id)
        history = self.get_budget_trend(client_id)
        latest_snapshot = history[-1] if history else None

        return {
            "client_id": client_id,
            "slo_target": slo.target_str,
            "error_budget_minutes": slo.error_budget_minutes,
            "active_alert_count": len(active_alerts),
            "critical_alerts": sum(1 for a in active_alerts if a.severity == AlertSeverity.CRITICAL),
            "budget_status": latest_snapshot.status if latest_snapshot else "UNKNOWN",
            "budget_remaining_pct": latest_snapshot.remaining_pct if latest_snapshot else None,
        }

    def recommend_escalation(self, client_id: str, burn_rate: float) -> str:
        """Recommend escalation action based on burn rate."""
        if burn_rate >= 14.4:
            return "PAGE_ONCALL_IMMEDIATELY"
        elif burn_rate >= 6.0:
            return "PAGE_ONCALL"
        elif burn_rate >= 3.0:
            return "CREATE_URGENT_TICKET"
        elif burn_rate >= 1.0:
            return "CREATE_TICKET"
        else:
            return "MONITOR"
