"""
Shared test fixtures for Proximity Works DevOps POC test suite.
"""
import sys
import os

# Add the POC root to path so sre modules can be imported
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from sre.slo_manager import SLOManager
from sre.cost_optimizer import CostOptimizer
from sre.incident_responder import IncidentResponder
from sre.k8s_manager import K8sClusterManager
from sre.gitops_pipeline import GitOpsPipeline


@pytest.fixture
def slo_manager():
    """Fresh SLOManager with pre-registered clients."""
    manager = SLOManager()
    manager.register_client("client_a", target_availability=0.999)
    manager.register_client("client_b", target_availability=0.9999)
    manager.register_client("client_c", target_availability=0.995)
    return manager


@pytest.fixture
def cost_optimizer():
    """Fresh CostOptimizer with pre-registered clients."""
    optimizer = CostOptimizer()
    optimizer.register_client("client_a", monthly_budget_usd=5000.0)
    optimizer.register_client("client_b", monthly_budget_usd=10000.0)
    optimizer.register_client("client_c", monthly_budget_usd=2000.0, anomaly_threshold_pct=15.0)
    return optimizer


@pytest.fixture
def incident_responder():
    """Fresh IncidentResponder with a pre-registered runbook."""
    responder = IncidentResponder()
    responder.register_runbook(
        "eks_node_unhealthy",
        name="EKS Node Unhealthy",
        steps=["Check node status", "Drain unhealthy node", "Trigger ASG replacement"],
        description="Steps to recover from EKS node failure",
        applicable_alerts=["NodeNotReady"],
    )
    return responder


@pytest.fixture
def k8s_manager():
    """Fresh K8sClusterManager with pre-registered clusters."""
    manager = K8sClusterManager()
    manager.register_cluster("cluster_a", "us-east-1", node_count=3)
    manager.register_cluster("cluster_b", "eu-west-1", node_count=5)
    return manager


@pytest.fixture
def gitops_pipeline():
    """Fresh GitOpsPipeline with pre-registered apps."""
    pipeline = GitOpsPipeline()
    pipeline.register_app("client_a", "api-service", "git@github.com:org/api.git", initial_version="v1.0.0")
    pipeline.register_app("client_a", "worker-service", "git@github.com:org/worker.git", initial_version="v1.0.0")
    return pipeline
