"""Tests for CostOptimizer — FinOps cost management engine."""
import pytest
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sre.cost_optimizer import (
    CostOptimizer, RightsizingAction, WorkloadType
)


class TestClientRegistration:
    def test_register_client_success(self, cost_optimizer):
        profile = cost_optimizer.get_client("client_a")
        assert profile.monthly_budget_usd == 5000.0

    def test_register_invalid_budget(self):
        opt = CostOptimizer()
        with pytest.raises(ValueError):
            opt.register_client("bad", monthly_budget_usd=0)

    def test_register_negative_budget(self):
        opt = CostOptimizer()
        with pytest.raises(ValueError):
            opt.register_client("bad", monthly_budget_usd=-100)

    def test_get_nonexistent_client(self, cost_optimizer):
        with pytest.raises(KeyError):
            cost_optimizer.get_client("nonexistent")

    def test_update_spend(self, cost_optimizer):
        cost_optimizer.update_spend("client_a", 1000.0)
        profile = cost_optimizer.get_client("client_a")
        assert profile.current_month_spend_usd == 1000.0

    def test_budget_utilisation(self, cost_optimizer):
        cost_optimizer.update_spend("client_a", 2500.0)
        profile = cost_optimizer.get_client("client_a")
        assert abs(profile.budget_utilisation_pct - 50.0) < 0.01

    def test_over_budget_flag(self, cost_optimizer):
        cost_optimizer.update_spend("client_a", 6000.0)
        profile = cost_optimizer.get_client("client_a")
        assert profile.is_over_budget


class TestRightsizing:
    def test_low_cpu_recommends_downsize(self, cost_optimizer):
        rec = cost_optimizer.get_rightsizing_recommendation(
            "client_a", "m5.4xlarge", avg_cpu_pct=8.0, avg_ram_pct=20.0
        )
        assert rec.action in (RightsizingAction.DOWNSIZE, RightsizingAction.TERMINATE)

    def test_optimal_cpu_returns_optimal(self, cost_optimizer):
        rec = cost_optimizer.get_rightsizing_recommendation(
            "client_a", "m5.xlarge", avg_cpu_pct=50.0, avg_ram_pct=50.0
        )
        assert rec.action == RightsizingAction.OPTIMAL

    def test_high_cpu_recommends_upsize(self, cost_optimizer):
        rec = cost_optimizer.get_rightsizing_recommendation(
            "client_a", "m5.large", avg_cpu_pct=90.0, avg_ram_pct=70.0
        )
        assert rec.action == RightsizingAction.UPSIZE

    def test_savings_calculated_on_downsize(self, cost_optimizer):
        rec = cost_optimizer.get_rightsizing_recommendation(
            "client_a", "m5.4xlarge", avg_cpu_pct=5.0, avg_ram_pct=10.0
        )
        assert rec.monthly_savings_usd >= 0

    def test_invalid_cpu_pct_negative(self, cost_optimizer):
        with pytest.raises(ValueError):
            cost_optimizer.get_rightsizing_recommendation(
                "client_a", "m5.large", avg_cpu_pct=-5.0
            )

    def test_invalid_cpu_pct_over_100(self, cost_optimizer):
        with pytest.raises(ValueError):
            cost_optimizer.get_rightsizing_recommendation(
                "client_a", "m5.large", avg_cpu_pct=105.0
            )


class TestSpotAnalysis:
    def test_batch_workload_spot_recommended(self, cost_optimizer):
        analysis = cost_optimizer.analyze_spot_feasibility(
            "client_a", "m5.xlarge", workload_type="batch"
        )
        assert analysis.is_spot_recommended

    def test_database_spot_not_recommended(self, cost_optimizer):
        analysis = cost_optimizer.analyze_spot_feasibility(
            "client_a", "r5.xlarge", workload_type="database"
        )
        assert not analysis.is_spot_recommended

    def test_critical_spot_not_recommended(self, cost_optimizer):
        analysis = cost_optimizer.analyze_spot_feasibility(
            "client_a", "m5.large", workload_type="critical"
        )
        assert not analysis.is_spot_recommended

    def test_spot_price_lower_than_on_demand(self, cost_optimizer):
        analysis = cost_optimizer.analyze_spot_feasibility(
            "client_a", "m5.2xlarge", workload_type="web"
        )
        assert analysis.spot_price_usd_hr < analysis.on_demand_price_usd_hr

    def test_spot_savings_positive(self, cost_optimizer):
        analysis = cost_optimizer.analyze_spot_feasibility(
            "client_a", "m5.xlarge", workload_type="batch"
        )
        assert analysis.estimated_savings_pct > 0

    def test_database_caveats_included(self, cost_optimizer):
        analysis = cost_optimizer.analyze_spot_feasibility(
            "client_a", "r5.large", workload_type="database"
        )
        assert len(analysis.caveats) > 0


class TestSavingsPlans:
    def test_1yr_savings_plan(self, cost_optimizer):
        comparison = cost_optimizer.compare_savings_plans(
            "client_a", monthly_on_demand_usd=1000.0, commitment_term_years=1
        )
        assert comparison.monthly_savings_plan_usd < 1000.0

    def test_3yr_saves_more_than_1yr(self, cost_optimizer):
        comp1 = cost_optimizer.compare_savings_plans("client_a", 1000.0, 1)
        comp3 = cost_optimizer.compare_savings_plans("client_a", 1000.0, 3)
        assert comp3.monthly_reserved_usd < comp1.monthly_reserved_usd

    def test_invalid_commitment_term(self, cost_optimizer):
        with pytest.raises(ValueError):
            cost_optimizer.compare_savings_plans("client_a", 1000.0, commitment_term_years=2)


class TestAnomalyDetection:
    def test_anomaly_detected_above_threshold(self, cost_optimizer):
        anomaly = cost_optimizer.detect_cost_anomaly(
            "client_a", "EC2", current_daily_cost_usd=150.0, baseline_daily_cost_usd=100.0
        )
        assert anomaly is not None

    def test_no_anomaly_within_threshold(self, cost_optimizer):
        anomaly = cost_optimizer.detect_cost_anomaly(
            "client_a", "S3", current_daily_cost_usd=105.0, baseline_daily_cost_usd=100.0
        )
        assert anomaly is None

    def test_critical_anomaly_on_large_spike(self, cost_optimizer):
        anomaly = cost_optimizer.detect_cost_anomaly(
            "client_a", "EKS", current_daily_cost_usd=400.0, baseline_daily_cost_usd=100.0
        )
        assert anomaly is not None
        assert anomaly.severity == "CRITICAL"

    def test_cost_report_generated(self, cost_optimizer):
        report = cost_optimizer.generate_cost_report("client_a")
        assert "monthly_budget_usd" in report
        assert report["monthly_budget_usd"] == 5000.0
