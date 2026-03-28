"""
GitOps Pipeline Manager — ArgoCD-style GitOps delivery for multi-client environments.

Features:
- Application registration and sync management
- Canary deployment with Prometheus-gated rollback
- Deployment history tracking
- Health check simulation
- Rollback automation

Usage:
    pipeline = GitOpsPipeline()
    pipeline.register_app("client_a", "api-service", "git@github.com:org/api.git", "main")
    result = pipeline.sync_app("client_a", "api-service", "v2.3.1")
    pipeline.evaluate_canary("client_a", "api-service", error_rate=0.001)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional


class SyncStatus(Enum):
    SYNCED = "Synced"
    OUT_OF_SYNC = "OutOfSync"
    SYNCING = "Syncing"
    FAILED = "Failed"
    UNKNOWN = "Unknown"


class HealthStatus(Enum):
    HEALTHY = "Healthy"
    PROGRESSING = "Progressing"
    DEGRADED = "Degraded"
    SUSPENDED = "Suspended"
    MISSING = "Missing"


class DeploymentStrategy(Enum):
    ROLLING = "rolling"
    CANARY = "canary"
    BLUE_GREEN = "blue_green"
    RECREATE = "recreate"


@dataclass
class AppSpec:
    app_name: str
    client_id: str
    repo_url: str
    target_branch: str
    namespace: str
    strategy: DeploymentStrategy
    sync_status: SyncStatus = SyncStatus.SYNCED
    health_status: HealthStatus = HealthStatus.HEALTHY
    current_version: str = "v0.0.0"
    target_version: str = "v0.0.0"
    created_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class DeploymentRecord:
    deploy_id: str
    app_name: str
    client_id: str
    from_version: str
    to_version: str
    strategy: DeploymentStrategy
    status: str  # success, failed, rolled_back
    deployed_at: datetime = field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    error_rate_at_deploy: float = 0.0
    rollback_triggered: bool = False


@dataclass
class CanaryState:
    app_name: str
    client_id: str
    canary_version: str
    stable_version: str
    canary_weight_pct: int  # % of traffic going to canary
    error_rate_threshold: float = 0.005  # 0.5% error rate triggers rollback
    current_error_rate: float = 0.0
    promoted: bool = False
    rolled_back: bool = False
    started_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def should_rollback(self) -> bool:
        return self.current_error_rate > self.error_rate_threshold and not self.promoted

    @property
    def is_healthy(self) -> bool:
        return self.current_error_rate <= self.error_rate_threshold


@dataclass
class SyncResult:
    app_name: str
    client_id: str
    success: bool
    from_version: str
    to_version: str
    message: str
    deploy_id: str
    synced_at: datetime = field(default_factory=datetime.utcnow)


class GitOpsPipeline:
    """
    ArgoCD-style GitOps pipeline for multi-client application delivery.
    """

    def __init__(self):
        self._apps: Dict[str, Dict[str, AppSpec]] = {}  # client_id -> {app_name: AppSpec}
        self._history: List[DeploymentRecord] = []
        self._canaries: Dict[str, CanaryState] = {}  # f"{client_id}/{app_name}"
        self._deploy_counter = 0

    def _canary_key(self, client_id: str, app_name: str) -> str:
        return f"{client_id}/{app_name}"

    def register_app(
        self,
        client_id: str,
        app_name: str,
        repo_url: str,
        target_branch: str = "main",
        namespace: str = "default",
        strategy: str = "rolling",
        initial_version: str = "v1.0.0",
    ) -> AppSpec:
        if client_id not in self._apps:
            self._apps[client_id] = {}
        if app_name in self._apps[client_id]:
            raise ValueError(f"App '{app_name}' already registered for client '{client_id}'")

        try:
            strat = DeploymentStrategy(strategy)
        except ValueError:
            strat = DeploymentStrategy.ROLLING

        app = AppSpec(
            app_name=app_name,
            client_id=client_id,
            repo_url=repo_url,
            target_branch=target_branch,
            namespace=namespace,
            strategy=strat,
            current_version=initial_version,
            target_version=initial_version,
        )
        self._apps[client_id][app_name] = app
        return app

    def get_app(self, client_id: str, app_name: str) -> AppSpec:
        apps = self._apps.get(client_id, {})
        if app_name not in apps:
            raise KeyError(f"App '{app_name}' not found for client '{client_id}'")
        return apps[app_name]

    def list_apps(self, client_id: str) -> List[str]:
        return list(self._apps.get(client_id, {}).keys())

    def sync_app(
        self,
        client_id: str,
        app_name: str,
        target_version: str,
        force: bool = False,
    ) -> SyncResult:
        app = self.get_app(client_id, app_name)
        self._deploy_counter += 1
        deploy_id = f"deploy-{client_id}-{app_name}-{self._deploy_counter:04d}"

        from_version = app.current_version
        app.sync_status = SyncStatus.SYNCING

        # Simulate sync
        app.target_version = target_version
        app.current_version = target_version
        app.sync_status = SyncStatus.SYNCED
        app.health_status = HealthStatus.HEALTHY

        record = DeploymentRecord(
            deploy_id=deploy_id,
            app_name=app_name,
            client_id=client_id,
            from_version=from_version,
            to_version=target_version,
            strategy=app.strategy,
            status="success",
        )
        self._history.append(record)

        return SyncResult(
            app_name=app_name,
            client_id=client_id,
            success=True,
            from_version=from_version,
            to_version=target_version,
            message=f"Successfully synced {app_name} to {target_version}",
            deploy_id=deploy_id,
        )

    def start_canary(
        self,
        client_id: str,
        app_name: str,
        canary_version: str,
        initial_weight_pct: int = 10,
        error_rate_threshold: float = 0.005,
    ) -> CanaryState:
        app = self.get_app(client_id, app_name)
        if not 1 <= initial_weight_pct <= 99:
            raise ValueError(f"initial_weight_pct must be 1-99, got {initial_weight_pct}")

        canary = CanaryState(
            app_name=app_name,
            client_id=client_id,
            canary_version=canary_version,
            stable_version=app.current_version,
            canary_weight_pct=initial_weight_pct,
            error_rate_threshold=error_rate_threshold,
        )
        self._canaries[self._canary_key(client_id, app_name)] = canary
        return canary

    def evaluate_canary(
        self,
        client_id: str,
        app_name: str,
        error_rate: float,
    ) -> CanaryState:
        key = self._canary_key(client_id, app_name)
        if key not in self._canaries:
            raise KeyError(f"No active canary for {app_name} / {client_id}")

        canary = self._canaries[key]
        canary.current_error_rate = error_rate

        if canary.should_rollback:
            canary.rolled_back = True
            self._deploy_counter += 1
            record = DeploymentRecord(
                deploy_id=f"rollback-{client_id}-{app_name}-{self._deploy_counter:04d}",
                app_name=app_name,
                client_id=client_id,
                from_version=canary.canary_version,
                to_version=canary.stable_version,
                strategy=DeploymentStrategy.CANARY,
                status="rolled_back",
                error_rate_at_deploy=error_rate,
                rollback_triggered=True,
            )
            self._history.append(record)

        return canary

    def promote_canary(self, client_id: str, app_name: str) -> CanaryState:
        key = self._canary_key(client_id, app_name)
        if key not in self._canaries:
            raise KeyError(f"No active canary for {app_name} / {client_id}")
        canary = self._canaries[key]
        if canary.rolled_back:
            raise ValueError("Cannot promote a rolled-back canary")
        canary.promoted = True
        canary.canary_weight_pct = 100

        app = self.get_app(client_id, app_name)
        app.current_version = canary.canary_version

        return canary

    def advance_canary_weight(
        self, client_id: str, app_name: str, new_weight_pct: int
    ) -> CanaryState:
        key = self._canary_key(client_id, app_name)
        if key not in self._canaries:
            raise KeyError(f"No active canary for {app_name} / {client_id}")
        canary = self._canaries[key]
        if canary.rolled_back or canary.promoted:
            raise ValueError("Canary is no longer active")
        if not 1 <= new_weight_pct <= 100:
            raise ValueError("new_weight_pct must be 1-100")
        canary.canary_weight_pct = new_weight_pct
        return canary

    def get_canary(self, client_id: str, app_name: str) -> Optional[CanaryState]:
        return self._canaries.get(self._canary_key(client_id, app_name))

    def get_deployment_history(
        self, client_id: Optional[str] = None, app_name: Optional[str] = None
    ) -> List[DeploymentRecord]:
        records = self._history
        if client_id:
            records = [r for r in records if r.client_id == client_id]
        if app_name:
            records = [r for r in records if r.app_name == app_name]
        return records

    def rollback_app(self, client_id: str, app_name: str) -> SyncResult:
        """Rollback to the last successful deployment version."""
        history = self.get_deployment_history(client_id=client_id, app_name=app_name)
        successful = [r for r in history if r.status == "success"]
        if len(successful) < 2:
            raise ValueError(f"Not enough deployment history to rollback {app_name}")

        # Roll back to the previous successful version
        prev_record = successful[-2]
        return self.sync_app(client_id, app_name, prev_record.to_version)

    def get_app_status_summary(self, client_id: str) -> Dict:
        apps = self._apps.get(client_id, {})
        synced = sum(1 for a in apps.values() if a.sync_status == SyncStatus.SYNCED)
        healthy = sum(1 for a in apps.values() if a.health_status == HealthStatus.HEALTHY)
        return {
            "client_id": client_id,
            "total_apps": len(apps),
            "synced": synced,
            "healthy": healthy,
            "out_of_sync": len(apps) - synced,
        }
