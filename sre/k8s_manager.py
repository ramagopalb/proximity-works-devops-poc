"""
Kubernetes Cluster Manager — Multi-client EKS cluster lifecycle management.

Features:
- Multi-client cluster registration and state tracking
- Node group management (on-demand + spot)
- HPA scaling simulation
- Network policy management
- Cluster health assessment

Usage:
    manager = K8sClusterManager()
    manager.register_cluster("client_a", "us-east-1", node_count=3)
    health = manager.get_cluster_health("client_a")
    manager.scale_node_group("client_a", "workers", desired=5)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional


class ClusterStatus(Enum):
    ACTIVE = "ACTIVE"
    UPDATING = "UPDATING"
    DEGRADED = "DEGRADED"
    FAILED = "FAILED"
    CREATING = "CREATING"
    DELETING = "DELETING"


class NodeStatus(Enum):
    READY = "Ready"
    NOT_READY = "NotReady"
    UNKNOWN = "Unknown"


class ScalingPolicy(Enum):
    MANUAL = "manual"
    HPA = "hpa"
    KEDA = "keda"


@dataclass
class NodeGroup:
    name: str
    instance_type: str
    min_size: int
    max_size: int
    desired_size: int
    use_spot: bool = False
    node_count_ready: int = 0
    created_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def is_healthy(self) -> bool:
        return self.node_count_ready >= self.desired_size

    @property
    def utilisation_pct(self) -> float:
        if self.max_size == 0:
            return 0.0
        return (self.desired_size / self.max_size) * 100


@dataclass
class ClusterSpec:
    cluster_id: str
    region: str
    kubernetes_version: str
    node_groups: List[NodeGroup]
    status: ClusterStatus
    created_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def total_nodes(self) -> int:
        return sum(ng.desired_size for ng in self.node_groups)

    @property
    def ready_nodes(self) -> int:
        return sum(ng.node_count_ready for ng in self.node_groups)


@dataclass
class HPAConfig:
    deployment: str
    min_replicas: int
    max_replicas: int
    target_cpu_pct: int
    current_replicas: int
    current_cpu_pct: float = 0.0

    @property
    def desired_replicas(self) -> int:
        if self.current_cpu_pct == 0:
            return self.min_replicas
        ratio = self.current_cpu_pct / self.target_cpu_pct
        desired = int(self.current_replicas * ratio)
        return max(self.min_replicas, min(self.max_replicas, desired))

    @property
    def is_scaling_up(self) -> bool:
        return self.desired_replicas > self.current_replicas

    @property
    def is_scaling_down(self) -> bool:
        return self.desired_replicas < self.current_replicas


@dataclass
class NetworkPolicy:
    name: str
    namespace: str
    pod_selector: Dict
    ingress_rules: List[Dict]
    egress_rules: List[Dict]
    created_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class ClusterHealthReport:
    cluster_id: str
    status: ClusterStatus
    total_nodes: int
    ready_nodes: int
    node_ready_pct: float
    unhealthy_node_groups: List[str]
    issues: List[str]
    score: int  # 0-100
    assessed_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def is_healthy(self) -> bool:
        return self.score >= 80


class K8sClusterManager:
    """
    Manages Kubernetes (EKS) clusters for multiple clients.
    """

    def __init__(self):
        self._clusters: Dict[str, ClusterSpec] = {}
        self._hpa_configs: Dict[str, Dict[str, HPAConfig]] = {}  # cluster_id -> {deployment: HPA}
        self._network_policies: Dict[str, List[NetworkPolicy]] = {}

    def register_cluster(
        self,
        cluster_id: str,
        region: str,
        node_count: int = 3,
        instance_type: str = "m5.xlarge",
        kubernetes_version: str = "1.29",
        use_spot: bool = False,
    ) -> ClusterSpec:
        if cluster_id in self._clusters:
            raise ValueError(f"Cluster '{cluster_id}' already registered")
        if node_count < 1:
            raise ValueError(f"node_count must be >= 1, got {node_count}")

        ng = NodeGroup(
            name="workers",
            instance_type=instance_type,
            min_size=1,
            max_size=max(node_count * 2, 6),
            desired_size=node_count,
            use_spot=use_spot,
            node_count_ready=node_count,
        )
        cluster = ClusterSpec(
            cluster_id=cluster_id,
            region=region,
            kubernetes_version=kubernetes_version,
            node_groups=[ng],
            status=ClusterStatus.ACTIVE,
        )
        self._clusters[cluster_id] = cluster
        self._hpa_configs[cluster_id] = {}
        self._network_policies[cluster_id] = []
        return cluster

    def get_cluster(self, cluster_id: str) -> ClusterSpec:
        if cluster_id not in self._clusters:
            raise KeyError(f"Cluster '{cluster_id}' not found")
        return self._clusters[cluster_id]

    def list_clusters(self) -> List[str]:
        return list(self._clusters.keys())

    def scale_node_group(
        self,
        cluster_id: str,
        node_group_name: str,
        desired: int,
    ) -> NodeGroup:
        cluster = self.get_cluster(cluster_id)
        for ng in cluster.node_groups:
            if ng.name == node_group_name:
                if desired < ng.min_size or desired > ng.max_size:
                    raise ValueError(
                        f"desired={desired} out of range [{ng.min_size}, {ng.max_size}]"
                    )
                ng.desired_size = desired
                ng.node_count_ready = desired
                return ng
        raise KeyError(f"Node group '{node_group_name}' not found in cluster '{cluster_id}'")

    def add_node_group(
        self,
        cluster_id: str,
        name: str,
        instance_type: str,
        min_size: int,
        max_size: int,
        desired_size: int,
        use_spot: bool = False,
    ) -> NodeGroup:
        cluster = self.get_cluster(cluster_id)
        for ng in cluster.node_groups:
            if ng.name == name:
                raise ValueError(f"Node group '{name}' already exists")
        if min_size > max_size or desired_size < min_size or desired_size > max_size:
            raise ValueError("Invalid node group size constraints")
        ng = NodeGroup(
            name=name,
            instance_type=instance_type,
            min_size=min_size,
            max_size=max_size,
            desired_size=desired_size,
            use_spot=use_spot,
            node_count_ready=desired_size,
        )
        cluster.node_groups.append(ng)
        return ng

    def register_hpa(
        self,
        cluster_id: str,
        deployment: str,
        min_replicas: int,
        max_replicas: int,
        target_cpu_pct: int = 70,
        current_replicas: int = 1,
    ) -> HPAConfig:
        self.get_cluster(cluster_id)
        if min_replicas < 1:
            raise ValueError("min_replicas must be >= 1")
        if max_replicas < min_replicas:
            raise ValueError("max_replicas must be >= min_replicas")
        if not 1 <= target_cpu_pct <= 100:
            raise ValueError("target_cpu_pct must be 1-100")

        hpa = HPAConfig(
            deployment=deployment,
            min_replicas=min_replicas,
            max_replicas=max_replicas,
            target_cpu_pct=target_cpu_pct,
            current_replicas=current_replicas,
        )
        self._hpa_configs[cluster_id][deployment] = hpa
        return hpa

    def update_hpa_metrics(
        self, cluster_id: str, deployment: str, current_cpu_pct: float
    ) -> HPAConfig:
        hpas = self._hpa_configs.get(cluster_id, {})
        if deployment not in hpas:
            raise KeyError(f"HPA for '{deployment}' not found in cluster '{cluster_id}'")
        hpa = hpas[deployment]
        hpa.current_cpu_pct = current_cpu_pct
        hpa.current_replicas = hpa.desired_replicas
        return hpa

    def get_hpa(self, cluster_id: str, deployment: str) -> HPAConfig:
        hpas = self._hpa_configs.get(cluster_id, {})
        if deployment not in hpas:
            raise KeyError(f"HPA for '{deployment}' not found")
        return hpas[deployment]

    def add_network_policy(
        self,
        cluster_id: str,
        name: str,
        namespace: str,
        pod_selector: Dict,
        ingress_rules: Optional[List[Dict]] = None,
        egress_rules: Optional[List[Dict]] = None,
    ) -> NetworkPolicy:
        self.get_cluster(cluster_id)
        policy = NetworkPolicy(
            name=name,
            namespace=namespace,
            pod_selector=pod_selector,
            ingress_rules=ingress_rules or [],
            egress_rules=egress_rules or [],
        )
        self._network_policies[cluster_id].append(policy)
        return policy

    def get_network_policies(self, cluster_id: str) -> List[NetworkPolicy]:
        return self._network_policies.get(cluster_id, [])

    def get_cluster_health(self, cluster_id: str) -> ClusterHealthReport:
        cluster = self.get_cluster(cluster_id)
        issues = []
        unhealthy_groups = []

        for ng in cluster.node_groups:
            if not ng.is_healthy:
                unhealthy_groups.append(ng.name)
                issues.append(f"Node group '{ng.name}': {ng.node_count_ready}/{ng.desired_size} nodes ready")

        total_nodes = cluster.total_nodes
        ready_nodes = cluster.ready_nodes
        ready_pct = (ready_nodes / total_nodes * 100) if total_nodes > 0 else 0.0

        if cluster.status == ClusterStatus.FAILED:
            issues.append("Cluster is in FAILED state")

        # Score: start at 100, deduct for issues
        score = 100
        if ready_pct < 100:
            score -= int((100 - ready_pct) * 0.8)
        if len(unhealthy_groups) > 0:
            score -= len(unhealthy_groups) * 10
        if cluster.status in (ClusterStatus.DEGRADED, ClusterStatus.FAILED):
            score -= 30
        score = max(0, score)

        return ClusterHealthReport(
            cluster_id=cluster_id,
            status=cluster.status,
            total_nodes=total_nodes,
            ready_nodes=ready_nodes,
            node_ready_pct=round(ready_pct, 1),
            unhealthy_node_groups=unhealthy_groups,
            issues=issues,
            score=score,
        )

    def simulate_node_failure(self, cluster_id: str, node_group_name: str, failed_count: int = 1) -> NodeGroup:
        cluster = self.get_cluster(cluster_id)
        for ng in cluster.node_groups:
            if ng.name == node_group_name:
                ng.node_count_ready = max(0, ng.node_count_ready - failed_count)
                if ng.node_count_ready < ng.desired_size:
                    cluster.status = ClusterStatus.DEGRADED
                return ng
        raise KeyError(f"Node group '{node_group_name}' not found")

    def upgrade_kubernetes_version(self, cluster_id: str, new_version: str) -> ClusterSpec:
        cluster = self.get_cluster(cluster_id)
        supported_versions = ["1.27", "1.28", "1.29", "1.30", "1.31"]
        if new_version not in supported_versions:
            raise ValueError(f"Unsupported Kubernetes version: {new_version}")
        current_minor = int(cluster.kubernetes_version.split(".")[1])
        new_minor = int(new_version.split(".")[1])
        if new_minor < current_minor:
            raise ValueError("Cannot downgrade Kubernetes version")
        cluster.kubernetes_version = new_version
        return cluster
