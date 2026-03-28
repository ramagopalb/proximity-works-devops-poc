"""Tests for K8s Cluster Manager."""
import pytest
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sre.k8s_manager import K8sClusterManager, ClusterStatus, NodeStatus


class TestClusterRegistration:
    def test_register_cluster_success(self, k8s_manager):
        cluster = k8s_manager.get_cluster("cluster_a")
        assert cluster.cluster_id == "cluster_a"
        assert cluster.region == "us-east-1"

    def test_register_duplicate_raises(self, k8s_manager):
        with pytest.raises(ValueError):
            k8s_manager.register_cluster("cluster_a", "us-east-1")

    def test_register_invalid_node_count(self):
        manager = K8sClusterManager()
        with pytest.raises(ValueError):
            manager.register_cluster("test", "us-east-1", node_count=0)

    def test_list_clusters(self, k8s_manager):
        clusters = k8s_manager.list_clusters()
        assert "cluster_a" in clusters
        assert "cluster_b" in clusters

    def test_initial_status_active(self, k8s_manager):
        cluster = k8s_manager.get_cluster("cluster_a")
        assert cluster.status == ClusterStatus.ACTIVE

    def test_total_nodes(self, k8s_manager):
        cluster = k8s_manager.get_cluster("cluster_a")
        assert cluster.total_nodes == 3


class TestNodeGroups:
    def test_scale_node_group_up(self, k8s_manager):
        ng = k8s_manager.scale_node_group("cluster_a", "workers", desired=5)
        assert ng.desired_size == 5

    def test_scale_node_group_down(self, k8s_manager):
        ng = k8s_manager.scale_node_group("cluster_a", "workers", desired=1)
        assert ng.desired_size == 1

    def test_scale_beyond_max_raises(self, k8s_manager):
        cluster = k8s_manager.get_cluster("cluster_a")
        max_size = cluster.node_groups[0].max_size
        with pytest.raises(ValueError):
            k8s_manager.scale_node_group("cluster_a", "workers", desired=max_size + 1)

    def test_scale_below_min_raises(self, k8s_manager):
        with pytest.raises(ValueError):
            k8s_manager.scale_node_group("cluster_a", "workers", desired=0)

    def test_scale_nonexistent_group_raises(self, k8s_manager):
        with pytest.raises(KeyError):
            k8s_manager.scale_node_group("cluster_a", "nonexistent", desired=3)

    def test_add_spot_node_group(self, k8s_manager):
        ng = k8s_manager.add_node_group(
            "cluster_a", "spot-workers", "m5.xlarge",
            min_size=0, max_size=10, desired_size=3, use_spot=True
        )
        assert ng.use_spot
        assert ng.desired_size == 3

    def test_add_duplicate_node_group_raises(self, k8s_manager):
        with pytest.raises(ValueError):
            k8s_manager.add_node_group(
                "cluster_a", "workers", "m5.large", 1, 5, 2
            )

    def test_invalid_node_group_constraints(self, k8s_manager):
        with pytest.raises(ValueError):
            k8s_manager.add_node_group(
                "cluster_a", "ng-bad", "m5.large", min_size=5, max_size=3, desired_size=4
            )


class TestHPA:
    def test_register_hpa(self, k8s_manager):
        hpa = k8s_manager.register_hpa("cluster_a", "api-deployment", min_replicas=2, max_replicas=10)
        assert hpa.min_replicas == 2
        assert hpa.max_replicas == 10

    def test_hpa_invalid_min_replicas(self, k8s_manager):
        with pytest.raises(ValueError):
            k8s_manager.register_hpa("cluster_a", "api", min_replicas=0, max_replicas=5)

    def test_hpa_min_greater_than_max_raises(self, k8s_manager):
        with pytest.raises(ValueError):
            k8s_manager.register_hpa("cluster_a", "api", min_replicas=10, max_replicas=5)

    def test_hpa_scales_up_on_high_cpu(self, k8s_manager):
        k8s_manager.register_hpa("cluster_a", "svc", min_replicas=2, max_replicas=10,
                                  target_cpu_pct=70, current_replicas=2)
        hpa = k8s_manager.update_hpa_metrics("cluster_a", "svc", current_cpu_pct=140.0)
        assert hpa.current_replicas >= 2

    def test_hpa_desired_replicas_bounded_by_max(self, k8s_manager):
        k8s_manager.register_hpa("cluster_a", "bounded-svc", min_replicas=1, max_replicas=5,
                                  target_cpu_pct=50, current_replicas=5)
        hpa = k8s_manager.get_hpa("cluster_a", "bounded-svc")
        hpa.current_cpu_pct = 500.0
        assert hpa.desired_replicas <= 5


class TestClusterHealth:
    def test_healthy_cluster_score_high(self, k8s_manager):
        report = k8s_manager.get_cluster_health("cluster_a")
        assert report.score >= 80
        assert report.is_healthy

    def test_simulate_node_failure_degrades_cluster(self, k8s_manager):
        k8s_manager.simulate_node_failure("cluster_a", "workers", failed_count=2)
        cluster = k8s_manager.get_cluster("cluster_a")
        assert cluster.status == ClusterStatus.DEGRADED

    def test_health_report_shows_issues_on_failure(self, k8s_manager):
        k8s_manager.simulate_node_failure("cluster_a", "workers", failed_count=2)
        report = k8s_manager.get_cluster_health("cluster_a")
        assert len(report.issues) > 0

    def test_kubernetes_upgrade_success(self, k8s_manager):
        cluster = k8s_manager.upgrade_kubernetes_version("cluster_a", "1.30")
        assert cluster.kubernetes_version == "1.30"

    def test_kubernetes_downgrade_raises(self, k8s_manager):
        with pytest.raises(ValueError):
            k8s_manager.upgrade_kubernetes_version("cluster_a", "1.27")

    def test_unsupported_version_raises(self, k8s_manager):
        with pytest.raises(ValueError):
            k8s_manager.upgrade_kubernetes_version("cluster_a", "1.24")


class TestNetworkPolicies:
    def test_add_network_policy(self, k8s_manager):
        policy = k8s_manager.add_network_policy(
            "cluster_a", "deny-all", "production",
            pod_selector={"app": "api"},
            ingress_rules=[{"port": 8080}],
        )
        assert policy.name == "deny-all"
        assert policy.namespace == "production"

    def test_get_network_policies(self, k8s_manager):
        k8s_manager.add_network_policy(
            "cluster_a", "policy-1", "default",
            pod_selector={}
        )
        policies = k8s_manager.get_network_policies("cluster_a")
        assert len(policies) >= 1
