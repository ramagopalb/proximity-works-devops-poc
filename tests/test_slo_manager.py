"""
Test suite for SLO Manager — 30 test cases covering:
- Client registration and validation
- Burn rate calculation (single and multi-window)
- Alert firing and resolution
- Error budget tracking
- SLO summaries and escalation recommendations
"""

import pytest
from sre.slo_manager import (
    SLOManager, SLOTarget, BurnRateResult, SLOAlert,
    AlertSeverity, AlertStatus, BURN_RATE_THRESHOLDS
)


class TestClientRegistration:
    def test_register_client_basic(self, slo_manager):
        assert "client_a" in slo_manager.list_clients()

    def test_register_client_returns_slo_target(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        assert isinstance(slo, SLOTarget)

    def test_register_client_stores_availability(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        assert slo.target_availability == 0.999

    def test_register_client_four_nines(self, slo_manager):
        slo = slo_manager.get_client("client_b")
        assert slo.target_availability == 0.9999

    def test_register_multiple_clients(self, slo_manager):
        assert len(slo_manager.list_clients()) == 3

    def test_register_invalid_availability_zero(self):
        m = SLOManager()
        with pytest.raises(ValueError):
            m.register_client("x", target_availability=0.0)

    def test_register_invalid_availability_one(self):
        m = SLOManager()
        with pytest.raises(ValueError):
            m.register_client("x", target_availability=1.0)

    def test_register_invalid_window_days(self):
        m = SLOManager()
        with pytest.raises(ValueError):
            m.register_client("x", target_availability=0.99, window_days=0)

    def test_get_unknown_client_raises(self, slo_manager):
        with pytest.raises(KeyError):
            slo_manager.get_client("nonexistent")

    def test_error_budget_fraction(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        assert abs(slo.error_budget_fraction - 0.001) < 1e-10

    def test_error_budget_minutes(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        # 30 days * 24 hours * 60 min * 0.001 = 43.2 minutes
        assert abs(slo.error_budget_minutes - 43.2) < 0.01


class TestBurnRateCalculation:
    def test_burn_rate_zero_errors(self, slo_manager):
        result = slo_manager.calculate_burn_rate("client_a", error_rate=0.0, window_hours=1)
        assert result.burn_rate == 0.0
        assert not result.is_alerting

    def test_burn_rate_at_budget(self, slo_manager):
        # Error rate equal to allowed rate → burn_rate == 1.0
        slo = slo_manager.get_client("client_a")
        result = slo_manager.calculate_burn_rate("client_a", error_rate=slo.error_budget_fraction, window_hours=1)
        assert abs(result.burn_rate - 1.0) < 1e-10

    def test_burn_rate_critical_1h_window(self, slo_manager):
        # error_rate = 14.4 * allowed → critical alert
        slo = slo_manager.get_client("client_a")
        high_error = slo.error_budget_fraction * 14.4
        result = slo_manager.calculate_burn_rate("client_a", error_rate=high_error, window_hours=1)
        assert result.burn_rate >= 14.4
        assert result.is_alerting
        assert result.severity == AlertSeverity.CRITICAL

    def test_burn_rate_critical_6h_window(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        high_error = slo.error_budget_fraction * 6.0
        result = slo_manager.calculate_burn_rate("client_a", error_rate=high_error, window_hours=6)
        assert result.is_alerting
        assert result.severity == AlertSeverity.CRITICAL

    def test_burn_rate_warning_24h_window(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        moderate_error = slo.error_budget_fraction * 3.0
        result = slo_manager.calculate_burn_rate("client_a", error_rate=moderate_error, window_hours=24)
        assert result.is_alerting
        assert result.severity == AlertSeverity.WARNING

    def test_burn_rate_no_alert_below_threshold(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        low_error = slo.error_budget_fraction * 0.5
        result = slo_manager.calculate_burn_rate("client_a", error_rate=low_error, window_hours=1)
        assert not result.is_alerting

    def test_burn_rate_invalid_error_rate_negative(self, slo_manager):
        with pytest.raises(ValueError):
            slo_manager.calculate_burn_rate("client_a", error_rate=-0.01)

    def test_burn_rate_invalid_error_rate_over_one(self, slo_manager):
        with pytest.raises(ValueError):
            slo_manager.calculate_burn_rate("client_a", error_rate=1.1)

    def test_evaluate_all_windows_returns_four_results(self, slo_manager):
        results = slo_manager.evaluate_all_windows("client_a", error_rate=0.001)
        assert len(results) == 4

    def test_evaluate_all_windows_covers_standard_windows(self, slo_manager):
        results = slo_manager.evaluate_all_windows("client_a", error_rate=0.001)
        windows = {r.window_hours for r in results}
        assert {1, 6, 24, 72}.issubset(windows)


class TestAlertManagement:
    def test_fire_alert_creates_alert(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        result = slo_manager.calculate_burn_rate("client_a", error_rate=slo.error_budget_fraction * 15, window_hours=1)
        alert = slo_manager.fire_alert("client_a", result)
        assert alert.status == AlertStatus.FIRING
        assert alert.client_id == "client_a"

    def test_fire_alert_assigns_severity(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        result = slo_manager.calculate_burn_rate("client_a", error_rate=slo.error_budget_fraction * 15, window_hours=1)
        alert = slo_manager.fire_alert("client_a", result)
        assert alert.severity == AlertSeverity.CRITICAL

    def test_get_active_alerts(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        result = slo_manager.calculate_burn_rate("client_a", error_rate=slo.error_budget_fraction * 15, window_hours=1)
        slo_manager.fire_alert("client_a", result)
        active = slo_manager.get_active_alerts("client_a")
        assert len(active) >= 1

    def test_resolve_alert(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        result = slo_manager.calculate_burn_rate("client_a", error_rate=slo.error_budget_fraction * 15, window_hours=1)
        alert = slo_manager.fire_alert("client_a", result)
        slo_manager.resolve_alert(alert.alert_id)
        assert slo_manager.get_active_alerts("client_a") == []

    def test_resolve_nonexistent_alert_returns_none(self, slo_manager):
        result = slo_manager.resolve_alert("nonexistent-alert-id")
        assert result is None


class TestErrorBudget:
    def test_record_budget_snapshot(self, slo_manager):
        snapshot = slo_manager.record_budget_snapshot("client_a", consumed_minutes=10.0)
        assert snapshot.consumed_minutes == 10.0

    def test_budget_remaining_calculation(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        snapshot = slo_manager.record_budget_snapshot("client_a", consumed_minutes=slo.error_budget_minutes / 2)
        assert abs(snapshot.remaining_pct - 50.0) < 1.0

    def test_budget_exhausted(self, slo_manager):
        slo = slo_manager.get_client("client_a")
        snapshot = slo_manager.record_budget_snapshot("client_a", consumed_minutes=slo.error_budget_minutes + 10)
        assert snapshot.is_exhausted

    def test_budget_trend_accumulates(self, slo_manager):
        slo_manager.record_budget_snapshot("client_a", consumed_minutes=5.0)
        slo_manager.record_budget_snapshot("client_a", consumed_minutes=10.0)
        trend = slo_manager.get_budget_trend("client_a")
        assert len(trend) == 2


class TestSLOSummary:
    def test_get_slo_summary_returns_dict(self, slo_manager):
        summary = slo_manager.get_slo_summary("client_a")
        assert isinstance(summary, dict)
        assert "slo_target" in summary

    def test_recommend_escalation_page_immediately(self, slo_manager):
        action = slo_manager.recommend_escalation("client_a", burn_rate=14.4)
        assert action == "PAGE_ONCALL_IMMEDIATELY"

    def test_recommend_escalation_monitor(self, slo_manager):
        action = slo_manager.recommend_escalation("client_a", burn_rate=0.5)
        assert action == "MONITOR"

    def test_recommend_escalation_create_ticket(self, slo_manager):
        action = slo_manager.recommend_escalation("client_a", burn_rate=3.5)
        assert action == "CREATE_URGENT_TICKET"
