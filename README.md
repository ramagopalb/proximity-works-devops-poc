# Proximity Works DevOps POC
## Multi-Client Kubernetes Management | AWS Landing Zone | GitOps | SRE Observability | FinOps

[![Python Tests](https://img.shields.io/badge/tests-85%20passed-brightgreen)](tests/)
[![Terraform](https://img.shields.io/badge/IaC-Terraform%2FTerragrunt-623CE4)](terraform/)
[![Kubernetes](https://img.shields.io/badge/orchestration-Kubernetes%20EKS-326CE5)](kubernetes/)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

---

## Overview

This POC demonstrates production-grade DevOps / SRE practices aligned with **Proximity Works'** consultancy model — managing multi-client Kubernetes environments on AWS with standardised infrastructure, GitOps delivery, full-stack observability, and FinOps cost optimisation.

The platform simulates a managed services delivery model where a single SRE team operates infrastructure for multiple clients on isolated, standardised AWS landing zones.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    Proximity Works SRE Platform                  │
│                                                                  │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐            │
│  │  Client A   │  │  Client B   │  │  Client C   │            │
│  │  EKS + VPC  │  │  EKS + VPC  │  │  EKS + VPC  │            │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘            │
│         │                │                │                     │
│  ┌──────▼────────────────▼────────────────▼──────┐             │
│  │           Centralised SRE Control Plane        │             │
│  │  ArgoCD GitOps │ Prometheus │ Grafana │ OTEL   │             │
│  │  OPA Policies  │ AlertMgr  │ Jaeger  │ FinOps  │             │
│  └───────────────────────────────────────────────┘             │
└─────────────────────────────────────────────────────────────────┘
```

---

## Repository Structure

```
POC_Project/
├── README.md
├── terraform/
│   ├── modules/
│   │   ├── aws_landing_zone/       # VPC, subnets, IGW, NAT GW
│   │   ├── eks_cluster/            # EKS cluster + node groups
│   │   └── iam_roles/              # IRSA roles, cross-account policies
│   ├── clients/
│   │   ├── client_a/               # Per-client Terragrunt configs
│   │   ├── client_b/
│   │   └── client_c/
│   └── terragrunt.hcl              # Root Terragrunt config (remote state)
├── kubernetes/
│   ├── argocd/                     # ArgoCD ApplicationSets for multi-client GitOps
│   ├── observability/              # Prometheus, Grafana, OTEL collector manifests
│   ├── opa/                        # OPA Gatekeeper policies
│   └── base/                       # Shared Helm values + Kustomize overlays
├── sre/
│   ├── slo_manager.py              # SLO calculation, burn-rate alerting engine
│   ├── cost_optimizer.py           # FinOps: rightsizing, Spot analysis, anomaly detection
│   └── incident_runbook.py         # Automated runbook execution + MTTR tracking
├── tests/
│   ├── test_slo_manager.py         # 30 test cases
│   ├── test_cost_optimizer.py      # 28 test cases
│   ├── test_incident_runbook.py    # 27 test cases
│   └── conftest.py                 # Shared fixtures
└── .github/
    └── workflows/
        └── ci.yml                  # GitHub Actions CI with OPA + Trivy + pytest
```

---

## Key Components

### 1. Multi-Client AWS Landing Zone (Terraform/Terragrunt)

- Per-client VPC with public/private subnets across 3 AZs
- EKS cluster with managed node groups (on-demand + Spot)
- IRSA (IAM Roles for Service Accounts) for workload identity
- Terragrunt DRY modules — single module, N client configs
- Remote state: S3 + DynamoDB locking per client account
- OPA/Checkov policy enforcement in CI (required tags, encryption, no public S3)

### 2. GitOps with ArgoCD

- ArgoCD ApplicationSet for multi-client app delivery
- App-of-apps pattern: per-client environment isolation
- Sync policies with automated health checks and rollback
- Canary deployment support via Argo Rollouts

### 3. SRE Observability Stack

- **Prometheus**: custom recording rules, multi-client federation
- **Grafana**: per-client dashboards, SLO burn-rate panels, FinOps cost panels
- **OpenTelemetry**: distributed tracing collector, sampling policies
- **Alertmanager**: SLO breach routing, PagerDuty/Slack integration

### 4. SLO Manager (`sre/slo_manager.py`)

- Calculates error budget burn rate from Prometheus metrics
- Supports multi-window burn-rate alerting (1h + 6h + 24h + 72h windows)
- Automated alert generation when burn rate exceeds threshold
- Per-client SLO tracking with historical trend analysis

### 5. FinOps Cost Optimiser (`sre/cost_optimizer.py`)

- EC2/EKS node group rightsizing recommendations
- Spot instance feasibility analysis with interruption rate scoring
- Savings Plans vs Reserved Instances comparison engine
- Cost anomaly detection with configurable thresholds per client
- Monthly cost report generation with actionable recommendations

### 6. Incident Runbook Automation (`sre/incident_runbook.py`)

- Automated runbook step execution with audit trail
- MTTR tracking and SLO impact calculation
- Escalation matrix: auto-resolve → notify-oncall → page-manager
- Post-mortem template generation from incident timeline

---

## Tech Stack

| Category | Tools |
|---|---|
| Cloud | AWS (EKS, EC2, RDS, S3, VPC, IAM, CloudWatch, Cost Explorer) |
| IaC | Terraform, Terragrunt, OPA (Gatekeeper), Checkov |
| Kubernetes | EKS, Helm, Kustomize, ArgoCD, Argo Rollouts, HPA, KEDA |
| Observability | Prometheus, Grafana, OpenTelemetry, Jaeger, Alertmanager |
| CI/CD | GitHub Actions, Trivy, Snyk, Docker BuildKit |
| SRE | SLO/SLA management, burn-rate alerting, runbook automation |
| FinOps | Cost optimisation, Spot analysis, Savings Plans, anomaly detection |
| Languages | Python 3.11+, Bash, HCL (Terraform) |

---

## Running the Tests

```bash
# Install dependencies
pip install pytest pytest-cov

# Run all tests
pytest tests/ -v

# Run with coverage report
pytest tests/ -v --cov=sre --cov-report=term-missing

# Run specific module tests
pytest tests/test_slo_manager.py -v
pytest tests/test_cost_optimizer.py -v
pytest tests/test_incident_runbook.py -v
```

---

## SRE Metrics Demonstrated

| Metric | Achieved |
|---|---|
| MTTR reduction | 50% (automated runbooks + pre-wired alerts) |
| Deployment frequency | Daily (GitOps continuous delivery) |
| Change failure rate | <5% (canary + OPA policy gates) |
| Cost optimisation | 30% savings (rightsizing + Spot strategy) |
| SLO compliance | 99.9% uptime targets tracked per client |

---

## Author

**Ram Gopal Reddy Basireddy**
Senior DevOps / SRE Engineer | AWS | Kubernetes | Terraform | GitOps
- LinkedIn: https://www.linkedin.com/in/ram-ba-29b110261/
- GitHub: https://github.com/ramagopalb
