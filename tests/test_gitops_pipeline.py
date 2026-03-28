"""Tests for GitOps Pipeline — canary deployments and ArgoCD-style sync."""
import pytest
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sre.gitops_pipeline import GitOpsPipeline, SyncStatus, HealthStatus, DeploymentStrategy


class TestAppRegistration:
    def test_register_app_success(self, gitops_pipeline):
        app = gitops_pipeline.get_app("client_a", "api-service")
        assert app.app_name == "api-service"
        assert app.client_id == "client_a"

    def test_register_duplicate_raises(self, gitops_pipeline):
        with pytest.raises(ValueError):
            gitops_pipeline.register_app("client_a", "api-service", "git@github.com:org/api.git")

    def test_list_apps(self, gitops_pipeline):
        apps = gitops_pipeline.list_apps("client_a")
        assert "api-service" in apps
        assert "worker-service" in apps

    def test_initial_sync_status(self, gitops_pipeline):
        app = gitops_pipeline.get_app("client_a", "api-service")
        assert app.sync_status == SyncStatus.SYNCED

    def test_initial_health_status(self, gitops_pipeline):
        app = gitops_pipeline.get_app("client_a", "api-service")
        assert app.health_status == HealthStatus.HEALTHY

    def test_get_nonexistent_app_raises(self, gitops_pipeline):
        with pytest.raises(KeyError):
            gitops_pipeline.get_app("client_a", "nonexistent")


class TestAppSync:
    def test_sync_updates_version(self, gitops_pipeline):
        result = gitops_pipeline.sync_app("client_a", "api-service", "v2.0.0")
        app = gitops_pipeline.get_app("client_a", "api-service")
        assert app.current_version == "v2.0.0"

    def test_sync_returns_success(self, gitops_pipeline):
        result = gitops_pipeline.sync_app("client_a", "api-service", "v2.0.0")
        assert result.success

    def test_sync_records_from_version(self, gitops_pipeline):
        result = gitops_pipeline.sync_app("client_a", "api-service", "v2.0.0")
        assert result.from_version == "v1.0.0"

    def test_sync_adds_to_history(self, gitops_pipeline):
        gitops_pipeline.sync_app("client_a", "api-service", "v2.0.0")
        history = gitops_pipeline.get_deployment_history(client_id="client_a", app_name="api-service")
        assert len(history) >= 1

    def test_rollback_to_previous_version(self, gitops_pipeline):
        gitops_pipeline.sync_app("client_a", "api-service", "v2.0.0")
        gitops_pipeline.sync_app("client_a", "api-service", "v3.0.0")
        result = gitops_pipeline.rollback_app("client_a", "api-service")
        assert result.success

    def test_rollback_insufficient_history_raises(self, gitops_pipeline):
        with pytest.raises(ValueError):
            gitops_pipeline.rollback_app("client_a", "api-service")


class TestCanaryDeployments:
    def test_start_canary(self, gitops_pipeline):
        canary = gitops_pipeline.start_canary("client_a", "api-service", "v2.0.0", initial_weight_pct=10)
        assert canary.canary_version == "v2.0.0"
        assert canary.canary_weight_pct == 10

    def test_canary_invalid_weight_raises(self, gitops_pipeline):
        with pytest.raises(ValueError):
            gitops_pipeline.start_canary("client_a", "api-service", "v2.0.0", initial_weight_pct=0)

    def test_canary_healthy_no_rollback(self, gitops_pipeline):
        gitops_pipeline.start_canary("client_a", "api-service", "v2.0.0")
        canary = gitops_pipeline.evaluate_canary("client_a", "api-service", error_rate=0.001)
        assert not canary.rolled_back

    def test_canary_high_error_triggers_rollback(self, gitops_pipeline):
        gitops_pipeline.start_canary("client_a", "api-service", "v2.0.0", error_rate_threshold=0.005)
        canary = gitops_pipeline.evaluate_canary("client_a", "api-service", error_rate=0.01)
        assert canary.rolled_back

    def test_canary_promote_success(self, gitops_pipeline):
        gitops_pipeline.start_canary("client_a", "api-service", "v2.0.0")
        gitops_pipeline.evaluate_canary("client_a", "api-service", error_rate=0.001)
        canary = gitops_pipeline.promote_canary("client_a", "api-service")
        assert canary.promoted

    def test_canary_promote_after_rollback_raises(self, gitops_pipeline):
        gitops_pipeline.start_canary("client_a", "api-service", "v2.0.0", error_rate_threshold=0.005)
        gitops_pipeline.evaluate_canary("client_a", "api-service", error_rate=0.01)
        with pytest.raises(ValueError):
            gitops_pipeline.promote_canary("client_a", "api-service")

    def test_advance_canary_weight(self, gitops_pipeline):
        gitops_pipeline.start_canary("client_a", "worker-service", "v2.0.0", initial_weight_pct=10)
        canary = gitops_pipeline.advance_canary_weight("client_a", "worker-service", new_weight_pct=50)
        assert canary.canary_weight_pct == 50

    def test_advance_weight_invalid_value_raises(self, gitops_pipeline):
        gitops_pipeline.start_canary("client_a", "worker-service", "v2.0.0")
        with pytest.raises(ValueError):
            gitops_pipeline.advance_canary_weight("client_a", "worker-service", new_weight_pct=101)

    def test_get_app_status_summary(self, gitops_pipeline):
        summary = gitops_pipeline.get_app_status_summary("client_a")
        assert summary["total_apps"] == 2
        assert summary["synced"] >= 0
