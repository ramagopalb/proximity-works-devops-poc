"""
FinOps Cost Optimiser — Multi-client AWS cost management for SRE platform.

Features:
- EC2/EKS node group rightsizing recommendations
- Spot instance feasibility analysis with interruption scoring
- Savings Plans vs Reserved Instances comparison
- Cost anomaly detection with configurable thresholds
- Monthly cost report generation

Usage:
    optimizer = CostOptimizer()
    optimizer.register_client("client_a", monthly_budget_usd=5000)
    rec = optimizer.get_rightsizing_recommendation("client_a", "m5.4xlarge", avg_cpu_pct=12.0)
    analysis = optimizer.analyze_spot_feasibility("client_a", "m5.2xlarge", workload_type="batch")
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional, Tuple


class WorkloadType(Enum):
    WEB = "web"           # Stateless, can tolerate interruptions
    BATCH = "batch"       # Can checkpoint and restart
    DATABASE = "database" # Stateful, should NOT use Spot
    AI_INFERENCE = "ai_inference"  # GPU, can use Spot for dev/test
    CRITICAL = "critical" # Must be on-demand


class RightsizingAction(Enum):
    DOWNSIZE = "downsize"
    UPSIZE = "upsize"
    OPTIMAL = "optimal"
    TERMINATE = "terminate"


# AWS EC2 instance pricing (USD/hour, us-east-1 approximations)
EC2_PRICING: Dict[str, Dict] = {
    "t3.micro":   {"vcpu": 2,  "ram_gb": 1,   "on_demand": 0.0104, "spot_discount": 0.70},
    "t3.small":   {"vcpu": 2,  "ram_gb": 2,   "on_demand": 0.0208, "spot_discount": 0.70},
    "t3.medium":  {"vcpu": 2,  "ram_gb": 4,   "on_demand": 0.0416, "spot_discount": 0.65},
    "t3.large":   {"vcpu": 2,  "ram_gb": 8,   "on_demand": 0.0832, "spot_discount": 0.65},
    "m5.large":   {"vcpu": 2,  "ram_gb": 8,   "on_demand": 0.096,  "spot_discount": 0.60},
    "m5.xlarge":  {"vcpu": 4,  "ram_gb": 16,  "on_demand": 0.192,  "spot_discount": 0.60},
    "m5.2xlarge": {"vcpu": 8,  "ram_gb": 32,  "on_demand": 0.384,  "spot_discount": 0.60},
    "m5.4xlarge": {"vcpu": 16, "ram_gb": 64,  "on_demand": 0.768,  "spot_discount": 0.58},
    "m5.8xlarge": {"vcpu": 32, "ram_gb": 128, "on_demand": 1.536,  "spot_discount": 0.55},
    "c5.large":   {"vcpu": 2,  "ram_gb": 4,   "on_demand": 0.085,  "spot_discount": 0.62},
    "c5.xlarge":  {"vcpu": 4,  "ram_gb": 8,   "on_demand": 0.170,  "spot_discount": 0.62},
    "c5.2xlarge": {"vcpu": 8,  "ram_gb": 16,  "on_demand": 0.340,  "spot_discount": 0.62},
    "r5.large":   {"vcpu": 2,  "ram_gb": 16,  "on_demand": 0.126,  "spot_discount": 0.58},
    "r5.xlarge":  {"vcpu": 4,  "ram_gb": 32,  "on_demand": 0.252,  "spot_discount": 0.58},
    "r5.2xlarge": {"vcpu": 8,  "ram_gb": 64,  "on_demand": 0.504,  "spot_discount": 0.58},
    "g4dn.xlarge":{"vcpu": 4,  "ram_gb": 16,  "on_demand": 0.526,  "spot_discount": 0.65},
}

# Spot interruption rates by instance family (lower = more stable)
SPOT_INTERRUPTION_RATES: Dict[str, float] = {
    "t3": 0.05,   # 5% — very stable
    "m5": 0.07,   # 7%
    "c5": 0.08,   # 8%
    "r5": 0.10,   # 10%
    "g4dn": 0.15, # 15% — GPU instances more volatile
    "m5a": 0.06,  # AMD alternative — stable
}


@dataclass
class RightsizingRecommendation:
    client_id: str
    current_instance: str
    recommended_instance: str
    action: RightsizingAction
    avg_cpu_pct: float
    avg_ram_pct: float
    monthly_current_cost_usd: float
    monthly_recommended_cost_usd: float
    monthly_savings_usd: float
    savings_pct: float
    reason: str
    generated_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class SpotAnalysis:
    client_id: str
    instance_type: str
    workload_type: str
    is_spot_recommended: bool
    spot_price_usd_hr: float
    on_demand_price_usd_hr: float
    estimated_savings_pct: float
    interruption_rate_pct: float
    risk_score: float  # 0-10 (0 = no risk, 10 = high risk)
    recommendation: str
    caveats: List[str]
    generated_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class SavingsPlanComparison:
    client_id: str
    commitment_term_years: int
    monthly_on_demand_usd: float
    monthly_savings_plan_usd: float
    monthly_reserved_usd: float
    savings_plan_savings_pct: float
    reserved_savings_pct: float
    recommended_option: str
    break_even_months: int
    generated_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class CostAnomaly:
    client_id: str
    anomaly_id: str
    service: str
    current_daily_cost_usd: float
    baseline_daily_cost_usd: float
    delta_usd: float
    delta_pct: float
    severity: str
    detected_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def is_significant(self) -> bool:
        return self.delta_pct > 20.0 or self.delta_usd > 50.0


@dataclass
class ClientCostProfile:
    client_id: str
    monthly_budget_usd: float
    current_month_spend_usd: float = 0.0
    anomaly_threshold_pct: float = 20.0  # Alert if daily cost > baseline by this %

    @property
    def budget_utilisation_pct(self) -> float:
        if self.monthly_budget_usd == 0:
            return 100.0
        return (self.current_month_spend_usd / self.monthly_budget_usd) * 100

    @property
    def is_over_budget(self) -> bool:
        return self.current_month_spend_usd > self.monthly_budget_usd


class CostOptimizer:
    """
    Multi-client AWS FinOps cost optimisation engine.
    Provides rightsizing, Spot analysis, Savings Plans comparison,
    and cost anomaly detection.
    """

    def __init__(self):
        self._clients: Dict[str, ClientCostProfile] = {}
        self._anomalies: Dict[str, List[CostAnomaly]] = {}
        self._anomaly_counter = 0

    def register_client(
        self,
        client_id: str,
        monthly_budget_usd: float,
        anomaly_threshold_pct: float = 20.0,
    ) -> ClientCostProfile:
        if monthly_budget_usd <= 0:
            raise ValueError(f"monthly_budget_usd must be > 0, got {monthly_budget_usd}")
        profile = ClientCostProfile(
            client_id=client_id,
            monthly_budget_usd=monthly_budget_usd,
            anomaly_threshold_pct=anomaly_threshold_pct,
        )
        self._clients[client_id] = profile
        self._anomalies[client_id] = []
        return profile

    def get_client(self, client_id: str) -> ClientCostProfile:
        if client_id not in self._clients:
            raise KeyError(f"Client '{client_id}' not registered")
        return self._clients[client_id]

    def update_spend(self, client_id: str, additional_spend_usd: float) -> ClientCostProfile:
        profile = self.get_client(client_id)
        if additional_spend_usd < 0:
            raise ValueError("additional_spend_usd cannot be negative")
        profile.current_month_spend_usd += additional_spend_usd
        return profile

    def _get_instance_info(self, instance_type: str) -> Dict:
        if instance_type not in EC2_PRICING:
            raise KeyError(f"Unknown instance type: {instance_type}")
        return EC2_PRICING[instance_type]

    def _hours_per_month(self) -> float:
        return 730.0  # Average hours per month

    def get_rightsizing_recommendation(
        self,
        client_id: str,
        current_instance: str,
        avg_cpu_pct: float,
        avg_ram_pct: float = 50.0,
        instance_count: int = 1,
    ) -> RightsizingRecommendation:
        """
        Recommend rightsizing based on CPU and RAM utilisation.

        Rules:
        - CPU < 10% and RAM < 30%: terminate or downsize 2 sizes
        - CPU < 20% and RAM < 50%: downsize 1 size
        - CPU 20-80% and RAM 20-80%: optimal
        - CPU > 80% or RAM > 80%: upsize
        """
        self.get_client(client_id)  # validate client exists

        if not 0 <= avg_cpu_pct <= 100:
            raise ValueError(f"avg_cpu_pct must be 0-100, got {avg_cpu_pct}")
        if not 0 <= avg_ram_pct <= 100:
            raise ValueError(f"avg_ram_pct must be 0-100, got {avg_ram_pct}")

        current_info = self._get_instance_info(current_instance)
        hours = self._hours_per_month()

        # Determine action and recommended instance
        instance_families = ["t3.micro", "t3.small", "t3.medium", "t3.large",
                             "m5.large", "m5.xlarge", "m5.2xlarge", "m5.4xlarge", "m5.8xlarge"]
        current_idx = instance_families.index(current_instance) \
            if current_instance in instance_families else -1

        if avg_cpu_pct < 10 and avg_ram_pct < 30:
            action = RightsizingAction.TERMINATE if current_idx <= 0 else RightsizingAction.DOWNSIZE
            new_idx = max(0, current_idx - 2)
            reason = f"Very low utilisation (CPU: {avg_cpu_pct:.1f}%, RAM: {avg_ram_pct:.1f}%) — strong downsize candidate"
        elif avg_cpu_pct < 20 and avg_ram_pct < 50:
            action = RightsizingAction.DOWNSIZE
            new_idx = max(0, current_idx - 1)
            reason = f"Low utilisation (CPU: {avg_cpu_pct:.1f}%, RAM: {avg_ram_pct:.1f}%) — downsize recommended"
        elif avg_cpu_pct > 80 or avg_ram_pct > 80:
            action = RightsizingAction.UPSIZE
            new_idx = min(len(instance_families) - 1, current_idx + 1)
            reason = f"High utilisation (CPU: {avg_cpu_pct:.1f}%, RAM: {avg_ram_pct:.1f}%) — upsize to prevent throttling"
        else:
            action = RightsizingAction.OPTIMAL
            new_idx = current_idx
            reason = f"Utilisation within target range (CPU: {avg_cpu_pct:.1f}%, RAM: {avg_ram_pct:.1f}%)"

        recommended_instance = instance_families[new_idx] if current_idx >= 0 else current_instance
        try:
            rec_info = self._get_instance_info(recommended_instance)
        except KeyError:
            rec_info = current_info

        monthly_current = current_info["on_demand"] * hours * instance_count
        monthly_recommended = rec_info["on_demand"] * hours * instance_count
        monthly_savings = monthly_current - monthly_recommended
        savings_pct = (monthly_savings / monthly_current * 100) if monthly_current > 0 else 0.0

        return RightsizingRecommendation(
            client_id=client_id,
            current_instance=current_instance,
            recommended_instance=recommended_instance,
            action=action,
            avg_cpu_pct=avg_cpu_pct,
            avg_ram_pct=avg_ram_pct,
            monthly_current_cost_usd=round(monthly_current, 2),
            monthly_recommended_cost_usd=round(monthly_recommended, 2),
            monthly_savings_usd=round(monthly_savings, 2),
            savings_pct=round(savings_pct, 1),
            reason=reason,
        )

    def analyze_spot_feasibility(
        self,
        client_id: str,
        instance_type: str,
        workload_type: str = "web",
        instance_count: int = 1,
    ) -> SpotAnalysis:
        """Analyse whether Spot instances are suitable for a given workload."""
        self.get_client(client_id)

        try:
            wtype = WorkloadType(workload_type)
        except ValueError:
            wtype = WorkloadType.WEB

        info = self._get_instance_info(instance_type)
        family = instance_type.split(".")[0]
        interruption_rate = SPOT_INTERRUPTION_RATES.get(family, 0.10)

        on_demand_price = info["on_demand"]
        spot_discount = info["spot_discount"]
        spot_price = on_demand_price * (1 - spot_discount)
        savings_pct = spot_discount * 100

        caveats = []
        is_recommended = False

        if wtype == WorkloadType.DATABASE:
            is_recommended = False
            risk_score = 9.0
            recommendation = "DO NOT USE SPOT — stateful database workload. Use Reserved Instances instead."
            caveats.append("Spot interruptions will cause data loss or corruption for stateful databases.")
        elif wtype == WorkloadType.CRITICAL:
            is_recommended = False
            risk_score = 8.0
            recommendation = "DO NOT USE SPOT — critical production workload requires guaranteed availability."
            caveats.append("Critical workloads require 99.9%+ availability. Use On-Demand with Reserved pricing.")
        elif wtype == WorkloadType.BATCH:
            is_recommended = True
            risk_score = max(1.0, interruption_rate * 50)
            recommendation = f"SPOT RECOMMENDED — batch workload can checkpoint/restart. Estimated {savings_pct:.0f}% savings."
            caveats.append("Implement checkpointing to handle Spot interruptions gracefully.")
            caveats.append("Use Spot interruption handler (2-minute warning) to drain and checkpoint.")
        elif wtype == WorkloadType.WEB:
            is_recommended = True
            risk_score = max(2.0, interruption_rate * 40)
            recommendation = f"SPOT SUITABLE — stateless web workload. Use mixed node group (70% Spot, 30% On-Demand). ~{savings_pct:.0f}% savings."
            caveats.append("Ensure minimum On-Demand baseline (30%) for availability floor.")
            caveats.append("Use PodDisruptionBudget to maintain minimum replicas during interruptions.")
        elif wtype == WorkloadType.AI_INFERENCE:
            is_recommended = interruption_rate < 0.12
            risk_score = max(3.0, interruption_rate * 60)
            recommendation = f"SPOT VIABLE for dev/test GPU workloads. {savings_pct:.0f}% savings vs on-demand GPU."
            caveats.append("For production inference: use On-Demand GPU. For training/dev: Spot acceptable.")
        else:
            is_recommended = False
            risk_score = 5.0
            recommendation = "REVIEW REQUIRED — unknown workload type."

        return SpotAnalysis(
            client_id=client_id,
            instance_type=instance_type,
            workload_type=workload_type,
            is_spot_recommended=is_recommended,
            spot_price_usd_hr=round(spot_price, 4),
            on_demand_price_usd_hr=on_demand_price,
            estimated_savings_pct=round(savings_pct, 1),
            interruption_rate_pct=round(interruption_rate * 100, 1),
            risk_score=round(risk_score, 1),
            recommendation=recommendation,
            caveats=caveats,
        )

    def compare_savings_plans(
        self,
        client_id: str,
        monthly_on_demand_usd: float,
        commitment_term_years: int = 1,
    ) -> SavingsPlanComparison:
        """Compare Compute Savings Plans vs Reserved Instances vs On-Demand."""
        self.get_client(client_id)

        if monthly_on_demand_usd <= 0:
            raise ValueError("monthly_on_demand_usd must be > 0")
        if commitment_term_years not in (1, 3):
            raise ValueError("commitment_term_years must be 1 or 3")

        # Typical discount rates (approximate AWS rates)
        sp_discount = 0.34 if commitment_term_years == 1 else 0.52  # Savings Plans
        ri_discount = 0.40 if commitment_term_years == 1 else 0.60  # Reserved Instances

        monthly_sp = monthly_on_demand_usd * (1 - sp_discount)
        monthly_ri = monthly_on_demand_usd * (1 - ri_discount)

        sp_savings_pct = sp_discount * 100
        ri_savings_pct = ri_discount * 100

        # Break-even: how many months until commitment cost < on-demand accumulation
        # Simplified: immediate savings, break-even at month 1 (already cheaper)
        break_even = 1 if commitment_term_years == 1 else 2

        if ri_savings_pct > sp_savings_pct + 5:
            recommended = f"RESERVED_INSTANCES_{commitment_term_years}YR"
        else:
            recommended = f"COMPUTE_SAVINGS_PLAN_{commitment_term_years}YR"

        return SavingsPlanComparison(
            client_id=client_id,
            commitment_term_years=commitment_term_years,
            monthly_on_demand_usd=round(monthly_on_demand_usd, 2),
            monthly_savings_plan_usd=round(monthly_sp, 2),
            monthly_reserved_usd=round(monthly_ri, 2),
            savings_plan_savings_pct=round(sp_savings_pct, 1),
            reserved_savings_pct=round(ri_savings_pct, 1),
            recommended_option=recommended,
            break_even_months=break_even,
        )

    def detect_cost_anomaly(
        self,
        client_id: str,
        service: str,
        current_daily_cost_usd: float,
        baseline_daily_cost_usd: float,
    ) -> Optional[CostAnomaly]:
        """Detect cost anomalies by comparing current vs baseline daily spend."""
        profile = self.get_client(client_id)

        if current_daily_cost_usd < 0 or baseline_daily_cost_usd < 0:
            raise ValueError("Cost values cannot be negative")

        if baseline_daily_cost_usd == 0:
            if current_daily_cost_usd > 0:
                delta_pct = 100.0
            else:
                return None
        else:
            delta_pct = ((current_daily_cost_usd - baseline_daily_cost_usd) / baseline_daily_cost_usd) * 100

        delta_usd = current_daily_cost_usd - baseline_daily_cost_usd

        # Only flag increases above threshold
        if delta_pct <= profile.anomaly_threshold_pct and delta_usd <= 0:
            return None

        if delta_pct > 100 or delta_usd > 200:
            severity = "CRITICAL"
        elif delta_pct > 50 or delta_usd > 100:
            severity = "HIGH"
        elif delta_pct > profile.anomaly_threshold_pct:
            severity = "MEDIUM"
        else:
            return None

        self._anomaly_counter += 1
        anomaly = CostAnomaly(
            client_id=client_id,
            anomaly_id=f"anomaly-{client_id}-{self._anomaly_counter:04d}",
            service=service,
            current_daily_cost_usd=round(current_daily_cost_usd, 2),
            baseline_daily_cost_usd=round(baseline_daily_cost_usd, 2),
            delta_usd=round(delta_usd, 2),
            delta_pct=round(delta_pct, 1),
            severity=severity,
        )
        self._anomalies[client_id].append(anomaly)
        return anomaly

    def get_anomalies(self, client_id: str) -> List[CostAnomaly]:
        return self._anomalies.get(client_id, [])

    def generate_cost_report(self, client_id: str) -> Dict:
        """Generate a monthly cost optimisation report for a client."""
        profile = self.get_client(client_id)
        anomalies = self.get_anomalies(client_id)

        return {
            "client_id": client_id,
            "monthly_budget_usd": profile.monthly_budget_usd,
            "current_spend_usd": round(profile.current_month_spend_usd, 2),
            "budget_utilisation_pct": round(profile.budget_utilisation_pct, 1),
            "is_over_budget": profile.is_over_budget,
            "anomaly_count": len(anomalies),
            "critical_anomalies": sum(1 for a in anomalies if a.severity == "CRITICAL"),
            "report_generated_at": datetime.utcnow().isoformat(),
        }
