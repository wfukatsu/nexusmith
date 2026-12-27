"""Security, DevSecOps, risk register, exception, and migration-gate review engine.

Pure Python analytical module with exact Decimal metrics and deterministic date
evaluation. No external calls or filesystem I/O.
"""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .brief import phrase, require

STAGES = ("development", "build_ci", "release_cd", "operations")
DOMAINS = (
    "access_control",
    "dependency_verification",
    "signing",
    "monitoring",
    "recovery_rollback",
)
SEVERITIES = ("critical", "high", "medium", "low")
REQUIREMENT_TYPES = ("non_waivable", "waivable")
EVIDENCE_STATUSES = ("verified", "missing", "expired", "stale", "revoked")
RISK_STATUSES = ("mitigated", "open", "accepted_with_exception")
EXCEPTION_STATUSES = ("approved", "pending", "revoked")
CLASSIFICATIONS = ("restricted", "confidential", "internal", "public")

_VERSIONED_REF_RE = re.compile(r"^[A-Z][A-Z0-9_-]{1,30}@[1-9][0-9]*$")
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def _parse_date(value, code="INVALID_DATE", path="", *, allow_none=False):
    if value is None:
        require(allow_none, code, path)
        return None
    require(isinstance(value, str) and bool(_DATE_RE.fullmatch(value)), code, path)
    try:
        return date.fromisoformat(value)
    except ValueError:
        require(False, code, path)


def _check_versioned_ref(value, code="INVALID_VERSIONED_REF", path=""):
    require(isinstance(value, str) and bool(_VERSIONED_REF_RE.fullmatch(value)), code, path)
    return value


def _pct(numerator, denominator):
    if denominator == 0:
        return Decimal("0.00")
    raw = (Decimal(numerator) * Decimal(100)) / Decimal(denominator)
    return raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _norm_person(name):
    return " ".join(name.strip().lower().split())


def example():
    """Return a synthetic, JSON-safe security & DevSecOps migration review input."""
    arch_ver = "ARCH-CORE-01@2"
    return {
        "fictional": True,
        "as_of": "2026-12-27",
        "system_name": "Fictional Commerce & Ledger Platform Migration",
        "architecture": {
            "diagram_id": "ARCH-CORE-01",
            "diagram_version": arch_ver,
            "reviewed_diagram_version": arch_ver,
            "components": [
                {
                    "id": "CMP-GW",
                    "name": "DMZ API Gateway & WAF",
                    "zone": "dmz",
                    "current_rev": 2,
                    "assessed_rev": 2,
                    "asset_ids": ["AST-03"],
                    "boundary_ids": ["TB-01"],
                },
                {
                    "id": "CMP-APP",
                    "name": "Order & Settlement Service Cluster",
                    "zone": "app-zone",
                    "current_rev": 2,
                    "assessed_rev": 2,
                    "asset_ids": ["AST-03"],
                    "boundary_ids": ["TB-01", "TB-02", "TB-03"],
                },
                {
                    "id": "CMP-DB",
                    "name": "Customer PII & Ledger Database",
                    "zone": "data-zone",
                    "current_rev": 2,
                    "assessed_rev": 2,
                    "asset_ids": ["AST-01"],
                    "boundary_ids": ["TB-02"],
                },
                {
                    "id": "CMP-CI",
                    "name": "Build, SBOM & Signing Pipeline",
                    "zone": "ci-zone",
                    "current_rev": 2,
                    "assessed_rev": 2,
                    "asset_ids": ["AST-02", "AST-03"],
                    "boundary_ids": ["TB-03"],
                },
                {
                    "id": "CMP-OPS",
                    "name": "SIEM & Immutable Backup Plane",
                    "zone": "ops-zone",
                    "current_rev": 2,
                    "assessed_rev": 2,
                    "asset_ids": ["AST-04"],
                    "boundary_ids": ["TB-04"],
                },
            ],
            "assets": [
                {
                    "id": "AST-01",
                    "name": "Customer PII & Order Ledger Database",
                    "classification": "confidential",
                    "zone": "data-zone",
                    "owner": "Data Governance Lead (D03)",
                    "evidence_ref": "EV-001@2",
                },
                {
                    "id": "AST-02",
                    "name": "Release Signing Keys & KMS Vault",
                    "classification": "restricted",
                    "zone": "security-zone",
                    "owner": "Cloud Security Specialist (S03)",
                    "evidence_ref": "EV-001@2",
                },
                {
                    "id": "AST-03",
                    "name": "Production API & Container Runtime",
                    "classification": "internal",
                    "zone": "app-zone",
                    "owner": "Platform Engineer (F08)",
                    "evidence_ref": "EV-001@2",
                },
                {
                    "id": "AST-04",
                    "name": "Audit Trail & Recovery Backup Vault",
                    "classification": "confidential",
                    "zone": "ops-zone",
                    "owner": "SRE Manager (F09)",
                    "evidence_ref": "EV-001@2",
                },
            ],
            "trust_boundaries": [
                {
                    "id": "TB-01",
                    "name": "Public Internet to DMZ API Gateway",
                    "from_zone": "internet",
                    "to_zone": "dmz",
                    "crossing_assets": ["AST-03"],
                    "controls": ["WAF rule set", "TLS 1.3", "OIDC JWT verification"],
                    "evidence_ref": "EV-001@2",
                },
                {
                    "id": "TB-02",
                    "name": "Application Zone to Data Zone",
                    "from_zone": "app-zone",
                    "to_zone": "data-zone",
                    "crossing_assets": ["AST-01"],
                    "controls": ["Least-privilege IAM role", "mTLS", "Tenant row isolation"],
                    "evidence_ref": "EV-001@2",
                },
                {
                    "id": "TB-03",
                    "name": "CI/CD Pipeline to Production Runtime",
                    "from_zone": "ci-zone",
                    "to_zone": "app-zone",
                    "crossing_assets": ["AST-02", "AST-03"],
                    "controls": ["Signed provenance check", "SBOM CVE gate", "Dual approval"],
                    "evidence_ref": "EV-001@2",
                },
                {
                    "id": "TB-04",
                    "name": "Operations Plane to Backup & Audit Store",
                    "from_zone": "ops-zone",
                    "to_zone": "backup-zone",
                    "crossing_assets": ["AST-04"],
                    "controls": ["Immutable WORM lock", "Break-glass MFA", "SIEM tamper alert"],
                    "evidence_ref": "EV-001@2",
                },
            ],
        },
        "evidence": [
            {
                "ref": "EV-001@2",
                "title": "Fictional threat-modeled architecture diagram & boundary inventory",
                "kind": "architecture_diagram",
                "status": "verified",
                "architecture_version": arch_ver,
                "valid_until": "2027-06-30",
                "source": "Fictional Security Architecture Review Package v2",
            },
            {
                "ref": "EV-002@2",
                "title": "IAM least-privilege policy diff and access matrix",
                "kind": "access_control",
                "status": "verified",
                "architecture_version": arch_ver,
                "valid_until": "2027-03-31",
                "source": "Fictional IAM Review Report 2026-12-18",
            },
            {
                "ref": "EV-003@2",
                "title": "Pinned lockfile & pre-commit secret/license scan log",
                "kind": "dependency_verification",
                "status": "verified",
                "architecture_version": arch_ver,
                "valid_until": "2027-03-31",
                "source": "Fictional Dev Pre-Commit Verification Run #412",
            },
            {
                "ref": "EV-004@2",
                "title": "CycloneDX SBOM and zero-critical Trivy scan report",
                "kind": "dependency_verification",
                "status": "verified",
                "architecture_version": arch_ver,
                "valid_until": "2027-03-31",
                "source": "Fictional CI Pipeline Build #908",
            },
            {
                "ref": "EV-005@2",
                "title": "Cosign artifact signature & SLSA provenance verification",
                "kind": "signing",
                "status": "verified",
                "architecture_version": arch_ver,
                "valid_until": "2027-03-31",
                "source": "Fictional Release Signing Verification Log #908",
            },
            {
                "ref": "EV-006@2",
                "title": "Production release two-person MFA approval record",
                "kind": "access_control",
                "status": "verified",
                "architecture_version": arch_ver,
                "valid_until": "2027-03-31",
                "source": "Fictional Change Advisory Log CHG-2026-12",
            },
            {
                "ref": "EV-007@2",
                "title": "Canary rollback and DB schema backout rehearsal transcript",
                "kind": "recovery_rollback",
                "status": "verified",
                "architecture_version": arch_ver,
                "valid_until": "2027-03-31",
                "source": "Fictional Staging Cutover Rehearsal #14",
            },
            {
                "ref": "EV-008@2",
                "title": "Core production SIEM alert latency test (excluding legacy batch)",
                "kind": "monitoring",
                "status": "verified",
                "architecture_version": arch_ver,
                "valid_until": "2027-03-31",
                "source": "Fictional SOC Alert Verification #22",
            },
            {
                "ref": "EV-009@2",
                "title": "Quarterly backup restore and RTO/RPO measurement drill",
                "kind": "recovery_rollback",
                "status": "verified",
                "architecture_version": arch_ver,
                "valid_until": "2027-03-31",
                "source": "Fictional DR Drill Record Q4-2026",
            },
            {
                "ref": "EV-010@2",
                "title": "Signed time-bound exception approval for legacy batch SIEM rule",
                "kind": "exception_approval",
                "status": "verified",
                "architecture_version": arch_ver,
                "valid_until": "2027-02-28",
                "source": "Fictional Security Governance Board Ticket EXC-001",
            },
        ],
        "risks": [
            {
                "id": "RSK-001",
                "title": "Unauthorized cross-zone access to Customer PII database",
                "asset_ids": ["AST-01"],
                "boundary_ids": ["TB-02"],
                "business_impact": "Regulatory breach, mandatory notification, and customer churn",
                "inherent_severity": "critical",
                "controls": ["Least-privilege IAM role", "mTLS between app and DB", "Row-level tenant isolation"],
                "control_ids": ["CHK-001", "CHK-005"],
                "owner": "Cloud Security Specialist (S03)",
                "due_date": "2026-12-20",
                "residual_severity": "low",
                "residual_risk": "Residual risk limited to privileged break-glass misuse, mitigated by MFA and immutable logs",
                "evidence_refs": ["EV-001@2", "EV-002@2", "EV-006@2"],
                "gate_ids": ["GATE-01", "GATE-02"],
                "status": "mitigated",
                "technical_action": "Maintain quarterly IAM least-privilege attestation",
            },
            {
                "id": "RSK-002",
                "title": "Tampered container image or vulnerable dependency promoted to production",
                "asset_ids": ["AST-02", "AST-03"],
                "boundary_ids": ["TB-03"],
                "business_impact": "Supply-chain compromise and unplanned service suspension",
                "inherent_severity": "critical",
                "controls": ["Pinned lockfiles", "CycloneDX SBOM critical CVE gate", "Artifact signature verification"],
                "control_ids": ["CHK-002", "CHK-003", "CHK-004"],
                "owner": "DevSecOps Specialist (S06)",
                "due_date": "2026-12-20",
                "residual_severity": "low",
                "residual_risk": "Zero-day upstream flaws remain possible until advisory publication; mitigated by rapid rebuild gate",
                "evidence_refs": ["EV-003@2", "EV-004@2", "EV-005@2"],
                "gate_ids": ["GATE-01", "GATE-02"],
                "status": "mitigated",
                "technical_action": "Keep SBOM and Cosign admission controller enforced on all clusters",
            },
            {
                "id": "RSK-003",
                "title": "Failed production cutover without verified rollback or backup restore",
                "asset_ids": ["AST-01", "AST-03", "AST-04"],
                "boundary_ids": ["TB-02", "TB-04"],
                "business_impact": "Extended outage exceeding 30-minute RTO and order data loss",
                "inherent_severity": "high",
                "controls": ["Canary rollback drill", "DB schema backout script", "Immutable backup restore test"],
                "control_ids": ["CHK-006", "CHK-008"],
                "owner": "SRE Manager (F09)",
                "due_date": "2026-12-22",
                "residual_severity": "low",
                "residual_risk": "Multi-region catastrophic event still requires manual DNS cutover within 30 minutes",
                "evidence_refs": ["EV-007@2", "EV-009@2"],
                "gate_ids": ["GATE-02"],
                "status": "mitigated",
                "technical_action": "Repeat quarterly backup restore drill before next major release",
            },
            {
                "id": "RSK-004",
                "title": "Delayed anomaly detection on legacy batch job logs during transition",
                "asset_ids": ["AST-04"],
                "boundary_ids": ["TB-04"],
                "business_impact": "Up to 24-hour detection delay for anomalous legacy batch exports",
                "inherent_severity": "medium",
                "controls": ["Daily manual SOC review of legacy batch export logs", "Time-bound exception EXC-001"],
                "control_ids": ["CHK-007"],
                "owner": "SRE Manager (F09)",
                "due_date": "2027-02-28",
                "residual_severity": "medium",
                "residual_risk": "Temporary 24-hour detection gap on legacy batch jobs accepted until 2027-02-28 under daily manual SOC review",
                "evidence_refs": ["EV-008@2", "EV-010@2"],
                "gate_ids": ["GATE-02"],
                "status": "accepted_with_exception",
                "technical_action": "Deploy automated SIEM correlation rule for legacy batch logs and pass 14-day zero-miss alert retest",
            },
        ],
        "devsecops_checks": [
            {
                "id": "CHK-001",
                "stage": "development",
                "domain": "access_control",
                "title": "Least-privilege repo and IAM role separation verified",
                "requirement_type": "non_waivable",
                "required_evidence_refs": ["EV-002@2"],
                "passed": True,
                "owner": "Cloud Security Specialist (S03)",
                "due_date": "2026-12-20",
                "gate_ids": ["GATE-01", "GATE-02"],
                "risk_ids": ["RSK-001"],
                "technical_action": "Enforce least-privilege IAM role boundaries before pilot",
            },
            {
                "id": "CHK-002",
                "stage": "development",
                "domain": "dependency_verification",
                "title": "Pinned dependency lockfiles and pre-commit secret/license checks",
                "requirement_type": "non_waivable",
                "required_evidence_refs": ["EV-003@2"],
                "passed": True,
                "owner": "DevSecOps Specialist (S06)",
                "due_date": "2026-12-20",
                "gate_ids": ["GATE-01", "GATE-02"],
                "risk_ids": ["RSK-002"],
                "technical_action": "Pin transitive dependencies and enable pre-commit scanners",
            },
            {
                "id": "CHK-003",
                "stage": "build_ci",
                "domain": "dependency_verification",
                "title": "CycloneDX SBOM generation and zero-critical CVE CI gate",
                "requirement_type": "non_waivable",
                "required_evidence_refs": ["EV-004@2"],
                "passed": True,
                "owner": "DevSecOps Specialist (S06)",
                "due_date": "2026-12-20",
                "gate_ids": ["GATE-01", "GATE-02"],
                "risk_ids": ["RSK-002"],
                "technical_action": "Remediate critical CVEs and publish signed CycloneDX SBOM",
            },
            {
                "id": "CHK-004",
                "stage": "build_ci",
                "domain": "signing",
                "title": "Cryptographic artifact signing and SLSA provenance verification",
                "requirement_type": "non_waivable",
                "required_evidence_refs": ["EV-005@2"],
                "passed": True,
                "owner": "DevSecOps Specialist (S06)",
                "due_date": "2026-12-20",
                "gate_ids": ["GATE-01", "GATE-02"],
                "risk_ids": ["RSK-002"],
                "technical_action": "Sign all release artifacts with KMS-backed key and verify provenance",
            },
            {
                "id": "CHK-005",
                "stage": "release_cd",
                "domain": "access_control",
                "title": "Separation of duties and MFA approval for production deployment",
                "requirement_type": "non_waivable",
                "required_evidence_refs": ["EV-006@2"],
                "passed": True,
                "owner": "Cloud Security Specialist (S03)",
                "due_date": "2026-12-22",
                "gate_ids": ["GATE-02"],
                "risk_ids": ["RSK-001"],
                "technical_action": "Require independent MFA release approver in CD pipeline",
            },
            {
                "id": "CHK-006",
                "stage": "release_cd",
                "domain": "recovery_rollback",
                "title": "Automated canary rollback and DB schema backout rehearsal",
                "requirement_type": "non_waivable",
                "required_evidence_refs": ["EV-007@2"],
                "passed": True,
                "owner": "SRE Manager (F09)",
                "due_date": "2026-12-22",
                "gate_ids": ["GATE-02"],
                "risk_ids": ["RSK-003"],
                "technical_action": "Verify automated rollback and DB backout runbook in staging",
            },
            {
                "id": "CHK-007",
                "stage": "operations",
                "domain": "monitoring",
                "title": "Automated SIEM anomaly correlation for legacy batch logs",
                "requirement_type": "waivable",
                "required_evidence_refs": ["EV-008@2"],
                "passed": False,
                "owner": "SRE Manager (F09)",
                "due_date": "2027-02-28",
                "gate_ids": ["GATE-02"],
                "risk_ids": ["RSK-004"],
                "technical_action": "Deploy automated SIEM correlation rule for legacy batch logs and pass 14-day zero-miss alert retest",
            },
            {
                "id": "CHK-008",
                "stage": "operations",
                "domain": "recovery_rollback",
                "title": "Immutable backup restore and RTO/RPO measurement drill",
                "requirement_type": "non_waivable",
                "required_evidence_refs": ["EV-009@2"],
                "passed": True,
                "owner": "SRE Manager (F09)",
                "due_date": "2026-12-22",
                "gate_ids": ["GATE-02"],
                "risk_ids": ["RSK-003"],
                "technical_action": "Execute full restore drill against immutable backup vault",
            },
        ],
        "exceptions": [
            {
                "id": "EXC-001",
                "check_id": "CHK-007",
                "risk_id": "RSK-004",
                "approver": "Security Strategist (S01)",
                "expires_on": "2027-02-28",
                "compensating_control": "Daily manual SOC review of legacy batch export logs with ticket sign-off",
                "retest_condition": "Automated SIEM correlation rule deployed and 14-day zero-miss alert test verified",
                "evidence_ref": "EV-010@2",
                "status": "approved",
            }
        ],
        "migration_gates": [
            {
                "id": "GATE-01",
                "name": "Pilot Environment Cutover",
                "phase": "pilot",
                "target_date": "2027-01-15",
                "architecture_version": arch_ver,
                "affected_assets": ["AST-01", "AST-02", "AST-03"],
                "affected_boundaries": ["TB-01", "TB-02", "TB-03"],
                "required_check_ids": ["CHK-001", "CHK-002", "CHK-003", "CHK-004"],
                "required_risk_ids": ["RSK-001", "RSK-002"],
            },
            {
                "id": "GATE-02",
                "name": "Production Traffic Cutover",
                "phase": "production",
                "target_date": "2027-02-01",
                "architecture_version": arch_ver,
                "affected_assets": ["AST-01", "AST-02", "AST-03", "AST-04"],
                "affected_boundaries": ["TB-01", "TB-02", "TB-03", "TB-04"],
                "required_check_ids": [
                    "CHK-001",
                    "CHK-002",
                    "CHK-003",
                    "CHK-004",
                    "CHK-005",
                    "CHK-006",
                    "CHK-007",
                    "CHK-008",
                ],
                "required_risk_ids": ["RSK-001", "RSK-002", "RSK-003", "RSK-004"],
            },
        ],
        "executive_statements": [
            {
                "risk_id": "RSK-004",
                "residual_severity": "medium",
                "owner": "SRE Manager (F09)",
                "due_date": "2027-02-28",
                "gate_ids": ["GATE-02"],
                "expected_gate_decision": "conditional_go",
                "summary": "Temporary 24-hour detection gap on legacy batch jobs accepted until 2027-02-28 under daily manual SOC review",
            }
        ],
        "technical_tasks": [
            {
                "task_id": "ACT-001",
                "risk_id": "RSK-004",
                "check_id": "CHK-007",
                "owner": "SRE Manager (F09)",
                "due_date": "2027-02-28",
                "gate_ids": ["GATE-02"],
                "action": "Deploy automated SIEM correlation rule for legacy batch logs and pass 14-day zero-miss alert retest",
            }
        ],
    }


def _validate_and_parse(data):
    require(isinstance(data, dict), "INVALID_RISK_INPUT", "root")
    require(type(data.get("fictional")) is bool, "INVALID_RISK_INPUT", "fictional")
    as_of = _parse_date(data.get("as_of"), "INVALID_DATE", "as_of")
    require(phrase(data.get("system_name"), 160), "INVALID_RISK_INPUT", "system_name")

    # Architecture
    arch = data.get("architecture")
    require(isinstance(arch, dict), "INVALID_ARCHITECTURE", "architecture")
    require(phrase(arch.get("diagram_id"), 60), "INVALID_ARCHITECTURE", "architecture.diagram_id")
    diagram_ver = _check_versioned_ref(arch.get("diagram_version"), "INVALID_VERSIONED_REF", "architecture.diagram_version")
    reviewed_ver = _check_versioned_ref(arch.get("reviewed_diagram_version"), "INVALID_VERSIONED_REF", "architecture.reviewed_diagram_version")

    # Evidence registry
    raw_ev = data.get("evidence")
    require(isinstance(raw_ev, list) and len(raw_ev) >= 1, "INVALID_EVIDENCE", "evidence")
    evidence_map = {}
    for idx, ev in enumerate(raw_ev):
        epath = f"evidence[{idx}]"
        require(isinstance(ev, dict), "INVALID_EVIDENCE", epath)
        ref = _check_versioned_ref(ev.get("ref"), "INVALID_VERSIONED_REF", f"{epath}.ref")
        require(ref not in evidence_map, "INVALID_EVIDENCE", f"{epath}.ref")
        require(phrase(ev.get("title"), 200), "INVALID_EVIDENCE", f"{epath}.title")
        require(phrase(ev.get("kind"), 60), "INVALID_EVIDENCE", f"{epath}.kind")
        require(ev.get("status") in EVIDENCE_STATUSES, "INVALID_EVIDENCE_STATUS", f"{epath}.status")
        ev_arch = _check_versioned_ref(ev.get("architecture_version"), "INVALID_VERSIONED_REF", f"{epath}.architecture_version")
        valid_until = _parse_date(ev.get("valid_until"), "INVALID_DATE", f"{epath}.valid_until", allow_none=True)
        require(phrase(ev.get("source"), 200), "INVALID_EVIDENCE", f"{epath}.source")
        evidence_map[ref] = {
            "ref": ref,
            "title": ev["title"],
            "kind": ev["kind"],
            "status": ev["status"],
            "architecture_version": ev_arch,
            "valid_until": valid_until,
            "valid_until_str": ev.get("valid_until"),
            "source": ev["source"],
        }

    # Assets
    raw_assets = arch.get("assets")
    require(isinstance(raw_assets, list) and len(raw_assets) >= 1, "INVALID_ASSETS", "architecture.assets")
    assets = {}
    for idx, a in enumerate(raw_assets):
        apath = f"architecture.assets[{idx}]"
        require(isinstance(a, dict), "INVALID_ASSETS", apath)
        aid = a.get("id")
        require(phrase(aid, 40) and aid not in assets, "INVALID_ASSETS", f"{apath}.id")
        require(phrase(a.get("name"), 160), "INVALID_ASSETS", f"{apath}.name")
        require(a.get("classification") in CLASSIFICATIONS, "INVALID_ASSETS", f"{apath}.classification")
        require(phrase(a.get("zone"), 60), "INVALID_ASSETS", f"{apath}.zone")
        require(phrase(a.get("owner"), 120), "INVALID_ASSETS", f"{apath}.owner")
        eref = _check_versioned_ref(a.get("evidence_ref"), "INVALID_VERSIONED_REF", f"{apath}.evidence_ref")
        assets[aid] = {
            "id": aid,
            "name": a["name"],
            "classification": a["classification"],
            "zone": a["zone"],
            "owner": a["owner"],
            "evidence_ref": eref,
        }

    # Trust boundaries
    raw_bounds = arch.get("trust_boundaries")
    require(isinstance(raw_bounds, list) and len(raw_bounds) >= 1, "INVALID_BOUNDARIES", "architecture.trust_boundaries")
    boundaries = {}
    for idx, b in enumerate(raw_bounds):
        bpath = f"architecture.trust_boundaries[{idx}]"
        require(isinstance(b, dict), "INVALID_BOUNDARIES", bpath)
        bid = b.get("id")
        require(phrase(bid, 40) and bid not in boundaries, "INVALID_BOUNDARIES", f"{bpath}.id")
        require(phrase(b.get("name"), 160), "INVALID_BOUNDARIES", f"{bpath}.name")
        require(phrase(b.get("from_zone"), 60), "INVALID_BOUNDARIES", f"{bpath}.from_zone")
        require(phrase(b.get("to_zone"), 60), "INVALID_BOUNDARIES", f"{bpath}.to_zone")
        crossing = b.get("crossing_assets")
        require(
            isinstance(crossing, list)
            and len(crossing) >= 1
            and all(isinstance(x, str) and x in assets for x in crossing)
            and len(set(crossing)) == len(crossing),
            "INVALID_BOUNDARIES",
            f"{bpath}.crossing_assets",
        )
        controls = b.get("controls")
        require(isinstance(controls, list) and len(controls) >= 1 and all(phrase(c, 160) for c in controls), "INVALID_BOUNDARIES", f"{bpath}.controls")
        eref = _check_versioned_ref(b.get("evidence_ref"), "INVALID_VERSIONED_REF", f"{bpath}.evidence_ref")
        boundaries[bid] = {
            "id": bid,
            "name": b["name"],
            "from_zone": b["from_zone"],
            "to_zone": b["to_zone"],
            "crossing_assets": list(crossing),
            "controls": list(controls),
            "evidence_ref": eref,
        }

    # Components (for granular configuration-change detection)
    raw_comps = arch.get("components", [])
    require(isinstance(raw_comps, list), "INVALID_COMPONENTS", "architecture.components")
    components = {}
    for idx, c in enumerate(raw_comps):
        cpath = f"architecture.components[{idx}]"
        require(isinstance(c, dict), "INVALID_COMPONENTS", cpath)
        cid = c.get("id")
        require(phrase(cid, 40) and cid not in components, "INVALID_COMPONENTS", f"{cpath}.id")
        require(phrase(c.get("name"), 160), "INVALID_COMPONENTS", f"{cpath}.name")
        require(phrase(c.get("zone"), 60), "INVALID_COMPONENTS", f"{cpath}.zone")
        require(type(c.get("current_rev")) is int and c["current_rev"] >= 1, "INVALID_COMPONENTS", f"{cpath}.current_rev")
        require(type(c.get("assessed_rev")) is int and c["assessed_rev"] >= 1, "INVALID_COMPONENTS", f"{cpath}.assessed_rev")
        c_assets = c.get("asset_ids", [])
        c_bounds = c.get("boundary_ids", [])
        require(isinstance(c_assets, list) and all(x in assets for x in c_assets), "INVALID_COMPONENTS", f"{cpath}.asset_ids")
        require(isinstance(c_bounds, list) and all(x in boundaries for x in c_bounds), "INVALID_COMPONENTS", f"{cpath}.boundary_ids")
        components[cid] = {
            "id": cid,
            "name": c["name"],
            "zone": c["zone"],
            "current_rev": c["current_rev"],
            "assessed_rev": c["assessed_rev"],
            "asset_ids": list(c_assets),
            "boundary_ids": list(c_bounds),
        }

    # Migration gates (parse IDs first so risks & checks can reference them)
    raw_gates = data.get("migration_gates")
    require(isinstance(raw_gates, list) and len(raw_gates) >= 1, "INVALID_GATES", "migration_gates")
    gate_ids_seen = set()
    for idx, g in enumerate(raw_gates):
        require(isinstance(g, dict), "INVALID_GATES", f"migration_gates[{idx}]")
        gid = g.get("id")
        require(phrase(gid, 40) and gid not in gate_ids_seen, "INVALID_GATES", f"migration_gates[{idx}].id")
        gate_ids_seen.add(gid)

    # DevSecOps checks
    raw_checks = data.get("devsecops_checks")
    require(isinstance(raw_checks, list) and len(raw_checks) >= 1, "INVALID_CHECKS", "devsecops_checks")
    checks = {}
    for idx, ch in enumerate(raw_checks):
        cpath = f"devsecops_checks[{idx}]"
        require(isinstance(ch, dict), "INVALID_CHECKS", cpath)
        cid = ch.get("id")
        require(phrase(cid, 40) and cid not in checks, "INVALID_CHECKS", f"{cpath}.id")
        require(ch.get("stage") in STAGES, "INVALID_STAGE", f"{cpath}.stage")
        require(ch.get("domain") in DOMAINS, "INVALID_DOMAIN", f"{cpath}.domain")
        require(phrase(ch.get("title"), 200), "INVALID_CHECKS", f"{cpath}.title")
        require(ch.get("requirement_type") in REQUIREMENT_TYPES, "INVALID_REQUIREMENT_TYPE", f"{cpath}.requirement_type")
        req_ev = ch.get("required_evidence_refs")
        require(isinstance(req_ev, list) and len(req_ev) >= 1, "INVALID_CHECKS", f"{cpath}.required_evidence_refs")
        for ridx, ref in enumerate(req_ev):
            _check_versioned_ref(ref, "INVALID_VERSIONED_REF", f"{cpath}.required_evidence_refs[{ridx}]")
        require(type(ch.get("passed")) is bool, "INVALID_CHECKS", f"{cpath}.passed")
        require(phrase(ch.get("owner"), 120), "INVALID_CHECKS", f"{cpath}.owner")
        due = _parse_date(ch.get("due_date"), "INVALID_DATE", f"{cpath}.due_date")
        c_gates = ch.get("gate_ids")
        require(isinstance(c_gates, list) and len(c_gates) >= 1 and all(g in gate_ids_seen for g in c_gates), "INVALID_CHECKS", f"{cpath}.gate_ids")
        c_risks = ch.get("risk_ids", [])
        require(isinstance(c_risks, list) and all(phrase(r, 40) for r in c_risks), "INVALID_CHECKS", f"{cpath}.risk_ids")
        require(phrase(ch.get("technical_action"), 240), "INVALID_CHECKS", f"{cpath}.technical_action")
        checks[cid] = {
            "id": cid,
            "stage": ch["stage"],
            "domain": ch["domain"],
            "title": ch["title"],
            "requirement_type": ch["requirement_type"],
            "required_evidence_refs": list(req_ev),
            "passed": ch["passed"],
            "owner": ch["owner"],
            "due_date": due,
            "due_date_str": ch["due_date"],
            "gate_ids": list(c_gates),
            "risk_ids": list(c_risks),
            "technical_action": ch["technical_action"],
        }

    # Risks
    raw_risks = data.get("risks")
    require(isinstance(raw_risks, list) and len(raw_risks) >= 1, "INVALID_RISKS", "risks")
    risks = {}
    for idx, r in enumerate(raw_risks):
        rpath = f"risks[{idx}]"
        require(isinstance(r, dict), "INVALID_RISKS", rpath)
        rid = r.get("id")
        require(phrase(rid, 40) and rid not in risks, "INVALID_RISKS", f"{rpath}.id")
        require(phrase(r.get("title"), 200), "INVALID_RISKS", f"{rpath}.title")
        r_assets = r.get("asset_ids")
        r_bounds = r.get("boundary_ids")
        require(isinstance(r_assets, list) and len(r_assets) >= 1 and all(x in assets for x in r_assets), "INVALID_RISKS", f"{rpath}.asset_ids")
        require(isinstance(r_bounds, list) and len(r_bounds) >= 1 and all(x in boundaries for x in r_bounds), "INVALID_RISKS", f"{rpath}.boundary_ids")
        require(phrase(r.get("business_impact"), 240), "INVALID_RISKS", f"{rpath}.business_impact")
        require(r.get("inherent_severity") in SEVERITIES, "INVALID_SEVERITY", f"{rpath}.inherent_severity")
        controls = r.get("controls")
        require(isinstance(controls, list) and len(controls) >= 1 and all(phrase(c, 200) for c in controls), "INVALID_RISKS", f"{rpath}.controls")
        ctrl_ids = r.get("control_ids", [])
        require(isinstance(ctrl_ids, list) and all(c in checks for c in ctrl_ids), "INVALID_RISKS", f"{rpath}.control_ids")
        require(phrase(r.get("owner"), 120), "INVALID_RISKS", f"{rpath}.owner")
        due = _parse_date(r.get("due_date"), "INVALID_DATE", f"{rpath}.due_date")
        require(r.get("residual_severity") in SEVERITIES, "INVALID_SEVERITY", f"{rpath}.residual_severity")
        require(phrase(r.get("residual_risk"), 300), "INVALID_RISKS", f"{rpath}.residual_risk")
        ev_refs = r.get("evidence_refs")
        require(isinstance(ev_refs, list) and len(ev_refs) >= 1, "INVALID_RISKS", f"{rpath}.evidence_refs")
        for eidx, ref in enumerate(ev_refs):
            _check_versioned_ref(ref, "INVALID_VERSIONED_REF", f"{rpath}.evidence_refs[{eidx}]")
        r_gates = r.get("gate_ids")
        require(isinstance(r_gates, list) and len(r_gates) >= 1 and all(g in gate_ids_seen for g in r_gates), "INVALID_RISKS", f"{rpath}.gate_ids")
        require(r.get("status") in RISK_STATUSES, "INVALID_RISK_STATUS", f"{rpath}.status")
        require(phrase(r.get("technical_action"), 240), "INVALID_RISKS", f"{rpath}.technical_action")
        risks[rid] = {
            "id": rid,
            "title": r["title"],
            "asset_ids": list(r_assets),
            "boundary_ids": list(r_bounds),
            "business_impact": r["business_impact"],
            "inherent_severity": r["inherent_severity"],
            "controls": list(controls),
            "control_ids": list(ctrl_ids),
            "owner": r["owner"],
            "due_date": due,
            "due_date_str": r["due_date"],
            "residual_severity": r["residual_severity"],
            "residual_risk": r["residual_risk"],
            "evidence_refs": list(ev_refs),
            "gate_ids": list(r_gates),
            "status": r["status"],
            "technical_action": r["technical_action"],
        }

    # Validate check risk_ids references
    for cid, ch in checks.items():
        require(all(rid in risks for rid in ch["risk_ids"]), "INVALID_REFERENCE", f"devsecops_checks.{cid}.risk_ids")

    # Parse full migration gate definitions
    gates = {}
    for idx, g in enumerate(raw_gates):
        gpath = f"migration_gates[{idx}]"
        gid = g["id"]
        require(phrase(g.get("name"), 140), "INVALID_GATES", f"{gpath}.name")
        require(phrase(g.get("phase"), 60), "INVALID_GATES", f"{gpath}.phase")
        target_date = _parse_date(g.get("target_date"), "INVALID_DATE", f"{gpath}.target_date")
        g_arch = _check_versioned_ref(g.get("architecture_version"), "INVALID_VERSIONED_REF", f"{gpath}.architecture_version")
        g_assets = g.get("affected_assets")
        g_bounds = g.get("affected_boundaries")
        g_checks = g.get("required_check_ids")
        g_risks = g.get("required_risk_ids")
        require(isinstance(g_assets, list) and len(g_assets) >= 1 and all(x in assets for x in g_assets), "INVALID_GATES", f"{gpath}.affected_assets")
        require(isinstance(g_bounds, list) and len(g_bounds) >= 1 and all(x in boundaries for x in g_bounds), "INVALID_GATES", f"{gpath}.affected_boundaries")
        require(isinstance(g_checks, list) and len(g_checks) >= 1 and all(x in checks for x in g_checks), "INVALID_GATES", f"{gpath}.required_check_ids")
        require(isinstance(g_risks, list) and len(g_risks) >= 1 and all(x in risks for x in g_risks), "INVALID_GATES", f"{gpath}.required_risk_ids")
        gates[gid] = {
            "id": gid,
            "name": g["name"],
            "phase": g["phase"],
            "target_date": target_date,
            "target_date_str": g["target_date"],
            "architecture_version": g_arch,
            "affected_assets": list(g_assets),
            "affected_boundaries": list(g_bounds),
            "required_check_ids": list(g_checks),
            "required_risk_ids": list(g_risks),
        }

    # Exceptions: allow missing/empty governance fields to be evaluated as INCOMPLETE_EXCEPTION holds,
    # while validating structural references (id, check_id, risk_id, date format if non-empty).
    raw_exc = data.get("exceptions", [])
    require(isinstance(raw_exc, list), "INVALID_EXCEPTIONS", "exceptions")
    exceptions = {}
    for idx, ex in enumerate(raw_exc):
        epath = f"exceptions[{idx}]"
        require(isinstance(ex, dict), "INVALID_EXCEPTIONS", epath)
        eid = ex.get("id")
        require(phrase(eid, 40) and eid not in exceptions, "INVALID_EXCEPTIONS", f"{epath}.id")
        chk_id = ex.get("check_id")
        rsk_id = ex.get("risk_id")
        require(isinstance(chk_id, str) and chk_id in checks, "INVALID_EXCEPTIONS", f"{epath}.check_id")
        require(isinstance(rsk_id, str) and rsk_id in risks, "INVALID_EXCEPTIONS", f"{epath}.risk_id")
        ex_status = ex.get("status")
        require(ex_status in EXCEPTION_STATUSES, "INVALID_EXCEPTION_STATUS", f"{epath}.status")
        approver = ex.get("approver")
        require(approver is None or isinstance(approver, str), "INVALID_EXCEPTIONS", f"{epath}.approver")
        expires_raw = ex.get("expires_on")
        expires_on = _parse_date(expires_raw, "INVALID_DATE", f"{epath}.expires_on", allow_none=True)
        comp = ex.get("compensating_control")
        require(comp is None or isinstance(comp, str), "INVALID_EXCEPTIONS", f"{epath}.compensating_control")
        retest = ex.get("retest_condition")
        require(retest is None or isinstance(retest, str), "INVALID_EXCEPTIONS", f"{epath}.retest_condition")
        eref = ex.get("evidence_ref")
        if eref is not None and eref != "":
            _check_versioned_ref(eref, "INVALID_VERSIONED_REF", f"{epath}.evidence_ref")
        exceptions[eid] = {
            "id": eid,
            "check_id": chk_id,
            "risk_id": rsk_id,
            "approver": (approver or "").strip(),
            "expires_on": expires_on,
            "expires_on_str": expires_raw or "",
            "compensating_control": (comp or "").strip(),
            "retest_condition": (retest or "").strip(),
            "evidence_ref": eref if eref else None,
            "status": ex_status,
        }

    # Optional supplied executive statements and technical tasks for cross-check alignment
    raw_exec = data.get("executive_statements")
    exec_statements = None
    if raw_exec is not None:
        require(isinstance(raw_exec, list), "INVALID_EXEC_STATEMENTS", "executive_statements")
        exec_statements = []
        for idx, st in enumerate(raw_exec):
            spath = f"executive_statements[{idx}]"
            require(isinstance(st, dict), "INVALID_EXEC_STATEMENTS", spath)
            require(st.get("risk_id") in risks, "INVALID_EXEC_STATEMENTS", f"{spath}.risk_id")
            require(st.get("residual_severity") in SEVERITIES, "INVALID_EXEC_STATEMENTS", f"{spath}.residual_severity")
            require(phrase(st.get("owner"), 120), "INVALID_EXEC_STATEMENTS", f"{spath}.owner")
            _parse_date(st.get("due_date"), "INVALID_DATE", f"{spath}.due_date")
            sgates = st.get("gate_ids")
            require(isinstance(sgates, list) and len(sgates) >= 1 and all(g in gates for g in sgates), "INVALID_EXEC_STATEMENTS", f"{spath}.gate_ids")
            require(st.get("expected_gate_decision") in ("approved", "conditional_go", "held"), "INVALID_EXEC_STATEMENTS", f"{spath}.expected_gate_decision")
            require(phrase(st.get("summary"), 300), "INVALID_EXEC_STATEMENTS", f"{spath}.summary")
            exec_statements.append(dict(st))

    raw_tech = data.get("technical_tasks")
    tech_tasks = None
    if raw_tech is not None:
        require(isinstance(raw_tech, list), "INVALID_TECH_TASKS", "technical_tasks")
        tech_tasks = []
        seen_tids = set()
        for idx, tk in enumerate(raw_tech):
            tpath = f"technical_tasks[{idx}]"
            require(isinstance(tk, dict), "INVALID_TECH_TASKS", tpath)
            tid = tk.get("task_id")
            require(phrase(tid, 40) and tid not in seen_tids, "INVALID_TECH_TASKS", f"{tpath}.task_id")
            seen_tids.add(tid)
            require(tk.get("risk_id") in risks, "INVALID_TECH_TASKS", f"{tpath}.risk_id")
            if tk.get("check_id") is not None:
                require(tk["check_id"] in checks, "INVALID_TECH_TASKS", f"{tpath}.check_id")
            require(phrase(tk.get("owner"), 120), "INVALID_TECH_TASKS", f"{tpath}.owner")
            _parse_date(tk.get("due_date"), "INVALID_DATE", f"{tpath}.due_date")
            tgates = tk.get("gate_ids")
            require(isinstance(tgates, list) and len(tgates) >= 1 and all(g in gates for g in tgates), "INVALID_TECH_TASKS", f"{tpath}.gate_ids")
            require(phrase(tk.get("action"), 240), "INVALID_TECH_TASKS", f"{tpath}.action")
            tech_tasks.append(dict(tk))

    return {
        "fictional": data["fictional"],
        "as_of": as_of,
        "as_of_str": data["as_of"],
        "system_name": data["system_name"],
        "diagram_id": arch["diagram_id"],
        "diagram_version": diagram_ver,
        "reviewed_diagram_version": reviewed_ver,
        "assets": assets,
        "boundaries": boundaries,
        "components": components,
        "evidence": evidence_map,
        "checks": checks,
        "risks": risks,
        "exceptions": exceptions,
        "gates": gates,
        "executive_statements": exec_statements,
        "technical_tasks": tech_tasks,
    }


def _evaluate_evidence_ref(ref, ctx):
    ev = ctx["evidence"].get(ref)
    if ev is None:
        return {"ref": ref, "valid": False, "code": "MISSING_EVIDENCE", "reason": f"Evidence {ref} is missing from registry"}
    if ev["status"] == "missing":
        return {"ref": ref, "valid": False, "code": "MISSING_EVIDENCE", "reason": f"Evidence {ref} status is missing"}
    if ev["status"] == "revoked":
        return {"ref": ref, "valid": False, "code": "REVOKED_EVIDENCE", "reason": f"Evidence {ref} has been revoked"}
    if ev["status"] == "stale":
        return {"ref": ref, "valid": False, "code": "STALE_EVIDENCE", "reason": f"Evidence {ref} is marked stale"}
    if ev["status"] == "expired" or (ev["valid_until"] is not None and ev["valid_until"] < ctx["as_of"]):
        return {
            "ref": ref,
            "valid": False,
            "code": "EXPIRED_EVIDENCE",
            "reason": f"Evidence {ref} expired on {ev['valid_until_str']} (as_of {ctx['as_of_str']})",
        }
    if ev["architecture_version"] != ctx["diagram_version"]:
        return {
            "ref": ref,
            "valid": False,
            "code": "ARCHITECTURE_CHANGED",
            "reason": (
                f"Evidence {ref} was collected for {ev['architecture_version']}, "
                f"not current {ctx['diagram_version']}"
            ),
        }
    return {"ref": ref, "valid": True, "code": "VERIFIED", "reason": "Verified"}


def analyze(data):
    """Evaluate security architecture, DevSecOps checks, exceptions, and migration gates."""
    ctx = _validate_and_parse(data)
    findings = []
    blocking_reasons = []

    def add_blocker(code, message):
        entry = f"{code}: {message}"
        if entry not in findings:
            findings.append(entry)
        if entry not in blocking_reasons:
            blocking_reasons.append(entry)

    # 1. Stage & domain coverage check
    covered_stages = {ch["stage"] for ch in ctx["checks"].values()}
    covered_domains = {ch["domain"] for ch in ctx["checks"].values()}
    missing_stages = [s for s in STAGES if s not in covered_stages]
    missing_domains = [d for d in DOMAINS if d not in covered_domains]
    if missing_stages:
        add_blocker("MISSING_STAGE_COVERAGE", f"Missing DevSecOps stages: {', '.join(missing_stages)}")
    if missing_domains:
        add_blocker("MISSING_DOMAIN_COVERAGE", f"Missing DevSecOps domains: {', '.join(missing_domains)}")

    # 2. Architecture & component configuration change detection
    diagram_changed = ctx["diagram_version"] != ctx["reviewed_diagram_version"]
    if diagram_changed:
        add_blocker(
            "ARCHITECTURE_CHANGED",
            f"Diagram version changed from reviewed {ctx['reviewed_diagram_version']} to {ctx['diagram_version']}",
        )
    drifted_components = {}
    for cid, comp in ctx["components"].items():
        if comp["current_rev"] != comp["assessed_rev"]:
            drifted_components[cid] = comp
            add_blocker(
                "ARCHITECTURE_CHANGED",
                f"Component {cid} ({comp['name']}) changed from assessed rev {comp['assessed_rev']} to rev {comp['current_rev']}",
            )

    # Validate asset & boundary diagram evidence references
    for aid, asset in ctx["assets"].items():
        ev_res = _evaluate_evidence_ref(asset["evidence_ref"], ctx)
        if not ev_res["valid"]:
            add_blocker(ev_res["code"], f"Asset {aid}: {ev_res['reason']}")
    for bid, bound in ctx["boundaries"].items():
        ev_res = _evaluate_evidence_ref(bound["evidence_ref"], ctx)
        if not ev_res["valid"]:
            add_blocker(ev_res["code"], f"Trust boundary {bid}: {ev_res['reason']}")

    # 3. Evaluate exceptions (non-waivable rejection, required fields, expiry, approval evidence)
    exc_by_check = {}
    exc_evals = {}
    for eid, ex in ctx["exceptions"].items():
        chk = ctx["checks"][ex["check_id"]]
        rsk = ctx["risks"][ex["risk_id"]]
        issues = []
        valid_active = True

        if chk["requirement_type"] == "non_waivable":
            valid_active = False
            issues.append(
                (
                    "NON_WAIVABLE_EXCEPTION_ATTEMPTED",
                    f"Exception {eid} attempts to waive non-waivable check {chk['id']} ({chk['domain']})",
                )
            )
        if ex["status"] != "approved":
            valid_active = False
            issues.append(("UNAPPROVED_EXCEPTION", f"Exception {eid} status is {ex['status']}"))
        missing_fields = [
            f
            for f, val in (
                ("approver", ex["approver"]),
                ("expires_on", ex["expires_on"]),
                ("compensating_control", ex["compensating_control"]),
                ("retest_condition", ex["retest_condition"]),
                ("evidence_ref", ex["evidence_ref"]),
            )
            if not val
        ]
        if missing_fields:
            valid_active = False
            issues.append(
                (
                    "INCOMPLETE_EXCEPTION",
                    f"Exception {eid} missing required fields: {', '.join(missing_fields)}",
                )
            )
        if ex["approver"] and (
            _norm_person(ex["approver"]) == _norm_person(chk["owner"])
            or _norm_person(ex["approver"]) == _norm_person(rsk["owner"])
        ):
            valid_active = False
            issues.append(
                (
                    "SELF_APPROVED_EXCEPTION",
                    f"Exception {eid} approver '{ex['approver']}' is not independent of check/risk owner",
                )
            )
        expired = False
        if ex["expires_on"] is not None and ex["expires_on"] < ctx["as_of"]:
            valid_active = False
            expired = True
            issues.append(
                (
                    "EXPIRED_EXCEPTION",
                    f"Exception {eid} for {chk['id']}/{rsk['id']} expired on {ex['expires_on_str']} (as_of {ctx['as_of_str']})",
                )
            )
        if ex["evidence_ref"]:
            ev_res = _evaluate_evidence_ref(ex["evidence_ref"], ctx)
            if not ev_res["valid"]:
                valid_active = False
                issues.append((ev_res["code"], f"Exception {eid} approval evidence: {ev_res['reason']}"))

        for code, msg in issues:
            add_blocker(code, msg)

        eval_state = (
            "active_valid"
            if valid_active
            else ("rejected_non_waivable" if chk["requirement_type"] == "non_waivable" else ("expired" if expired else "invalid"))
        )
        exc_evals[eid] = {
            **ex,
            "requirement_type": chk["requirement_type"],
            "valid_active": valid_active,
            "expired": expired,
            "evaluation_status": eval_state,
            "issues": [f"{c}: {m}" for c, m in issues],
        }
        exc_by_check.setdefault(chk["id"], []).append(exc_evals[eid])

    # 4. Evaluate DevSecOps checks
    check_evals = {}
    for cid, ch in ctx["checks"].items():
        ev_checks = [_evaluate_evidence_ref(ref, ctx) for ref in ch["required_evidence_refs"]]
        ev_issues = [res for res in ev_checks if not res["valid"]]
        for res in ev_issues:
            add_blocker(res["code"], f"Check {cid} ({ch['stage']}/{ch['domain']}): {res['reason']}")

        linked_excs = exc_by_check.get(cid, [])
        valid_exc = next((e for e in linked_excs if e["valid_active"]), None)

        if ev_issues:
            outcome = "blocked_evidence"
            blocks_gate = True
            blocker_codes = [res["code"] for res in ev_issues]
        elif ch["passed"]:
            outcome = "passed"
            blocks_gate = False
            blocker_codes = []
        elif valid_exc is not None:
            outcome = "waived_temporarily"
            blocks_gate = False
            blocker_codes = []
        else:
            outcome = "failed"
            blocks_gate = True
            if linked_excs:
                blocker_codes = [
                    "NON_WAIVABLE_EXCEPTION_ATTEMPTED"
                    if e["requirement_type"] == "non_waivable"
                    else ("EXPIRED_EXCEPTION" if e["expired"] else "INCOMPLETE_EXCEPTION")
                    for e in linked_excs
                ]
            else:
                blocker_codes = ["FAILED_CHECK"]
                add_blocker(
                    "FAILED_CHECK",
                    f"Check {cid} ({ch['stage']}/{ch['domain']}, {ch['requirement_type']}) failed without valid exception",
                )

        check_evals[cid] = {
            **ch,
            "evidence_results": ev_checks,
            "evidence_valid": not ev_issues,
            "outcome": outcome,
            "blocks_gate": blocks_gate,
            "blocker_codes": sorted(set(blocker_codes)),
            "active_exception_id": valid_exc["id"] if valid_exc else None,
            "exception_ids": [e["id"] for e in linked_excs],
        }

    # 5. Evaluate Risk Register entries
    risk_evals = {}
    for rid, rsk in ctx["risks"].items():
        ev_checks = [_evaluate_evidence_ref(ref, ctx) for ref in rsk["evidence_refs"]]
        ev_issues = [res for res in ev_checks if not res["valid"]]
        for res in ev_issues:
            add_blocker(res["code"], f"Risk {rid}: {res['reason']}")

        ctrl_outcomes = [check_evals[cid] for cid in rsk["control_ids"]]
        blocked_ctrls = [c for c in ctrl_outcomes if c["blocks_gate"]]
        waived_ctrls = [c for c in ctrl_outcomes if c["outcome"] == "waived_temporarily"]
        overdue = rsk["status"] == "open" and rsk["due_date"] < ctx["as_of"]
        high_open = rsk["status"] == "open" and rsk["residual_severity"] in ("critical", "high")

        risk_blockers = [res["code"] for res in ev_issues]
        if overdue:
            add_blocker("OVERDUE_REMEDIATION", f"Risk {rid} remediation overdue since {rsk['due_date_str']}")
            risk_blockers.append("OVERDUE_REMEDIATION")
        if high_open:
            add_blocker("UNMITIGATED_HIGH_RISK", f"Risk {rid} remains open with {rsk['residual_severity']} residual severity")
            risk_blockers.append("UNMITIGATED_HIGH_RISK")
        if blocked_ctrls:
            for c in blocked_ctrls:
                risk_blockers.extend(c["blocker_codes"])

        # If risk status claims accepted_with_exception, require at least one valid active exception linked to it.
        risk_excs = [e for e in exc_evals.values() if e["risk_id"] == rid]
        valid_risk_exc = next((e for e in risk_excs if e["valid_active"]), None)
        if rsk["status"] == "accepted_with_exception" and valid_risk_exc is None:
            add_blocker("INVALID_RISK_EXCEPTION", f"Risk {rid} marked accepted_with_exception without an active valid exception")
            risk_blockers.append("INVALID_RISK_EXCEPTION")

        needs_tracking = (
            rsk["status"] != "mitigated"
            or bool(risk_blockers)
            or bool(waived_ctrls)
        )
        risk_evals[rid] = {
            **rsk,
            "evidence_valid": not ev_issues,
            "evidence_results": ev_checks,
            "active_exception_id": valid_risk_exc["id"] if valid_risk_exc else None,
            "blocked": bool(risk_blockers),
            "blocker_codes": sorted(set(risk_blockers)),
            "needs_tracking": needs_tracking,
        }

    # 6. Evaluate Migration Gates
    gate_evals = {}
    for gid, gate in ctx["gates"].items():
        gate_blockers = []
        gate_conditions = []

        if diagram_changed:
            gate_blockers.append(
                f"ARCHITECTURE_CHANGED: diagram {ctx['reviewed_diagram_version']} -> {ctx['diagram_version']}"
            )
        if gate["architecture_version"] != ctx["diagram_version"]:
            msg = (
                f"ARCHITECTURE_CHANGED: gate {gid} prepared for {gate['architecture_version']}, "
                f"current diagram is {ctx['diagram_version']}"
            )
            add_blocker("ARCHITECTURE_CHANGED", msg)
            gate_blockers.append(msg)

        g_assets = set(gate["affected_assets"])
        g_bounds = set(gate["affected_boundaries"])
        for cid, comp in drifted_components.items():
            if g_assets.intersection(comp["asset_ids"]) or g_bounds.intersection(comp["boundary_ids"]):
                gate_blockers.append(
                    f"ARCHITECTURE_CHANGED: component {cid} rev {comp['assessed_rev']} -> {comp['current_rev']}"
                )

        for aid in gate["affected_assets"]:
            res = _evaluate_evidence_ref(ctx["assets"][aid]["evidence_ref"], ctx)
            if not res["valid"]:
                gate_blockers.append(f"{res['code']}: asset {aid} ({res['ref']})")
        for bid in gate["affected_boundaries"]:
            res = _evaluate_evidence_ref(ctx["boundaries"][bid]["evidence_ref"], ctx)
            if not res["valid"]:
                gate_blockers.append(f"{res['code']}: boundary {bid} ({res['ref']})")

        for cid in gate["required_check_ids"]:
            ch = check_evals[cid]
            if ch["blocks_gate"]:
                gate_blockers.append(f"{','.join(ch['blocker_codes'])}: check {cid}")
            elif ch["outcome"] == "waived_temporarily":
                ex = exc_evals[ch["active_exception_id"]]
                gate_conditions.append(
                    f"Time-bound exception {ex['id']} on {cid} (expires {ex['expires_on_str']})"
                )

        for rid in gate["required_risk_ids"]:
            rsk = risk_evals[rid]
            if rsk["blocked"]:
                gate_blockers.append(f"{','.join(rsk['blocker_codes'])}: risk {rid}")

        if missing_stages:
            gate_blockers.append(f"MISSING_STAGE_COVERAGE: {', '.join(missing_stages)}")
        if missing_domains:
            gate_blockers.append(f"MISSING_DOMAIN_COVERAGE: {', '.join(missing_domains)}")

        decision = "held" if gate_blockers else ("conditional_go" if gate_conditions else "approved")
        gate_evals[gid] = {
            **gate,
            "decision": decision,
            "blockers": gate_blockers,
            "conditions": gate_conditions,
        }

    # 7. Executive Residual-Risk Narrative vs Technical Action List Alignment
    # Canonical derived tracking set: every risk that needs active tracking (open, excepted, or blocked).
    tracked_risks = [r for r in risk_evals.values() if r["needs_tracking"]]
    exec_brief = []
    tech_actions = []
    for idx, rsk in enumerate(tracked_risks, 1):
        ex = exc_evals[rsk["active_exception_id"]] if rsk["active_exception_id"] else None
        gate_decisions = {gid: gate_evals[gid]["decision"] for gid in rsk["gate_ids"]}
        overall_gate = (
            "held"
            if "held" in gate_decisions.values()
            else ("conditional_go" if "conditional_go" in gate_decisions.values() else "approved")
        )
        exec_brief.append(
            {
                "risk_id": rsk["id"],
                "title": rsk["title"],
                "business_impact": rsk["business_impact"],
                "residual_severity": rsk["residual_severity"],
                "residual_risk": rsk["residual_risk"],
                "owner": rsk["owner"],
                "due_date": rsk["due_date_str"],
                "gate_ids": rsk["gate_ids"],
                "gate_decision": overall_gate,
                "evidence_refs": rsk["evidence_refs"],
                "exception_id": ex["id"] if ex else None,
                "retest_condition": ex["retest_condition"] if ex else None,
            }
        )
        primary_check = rsk["control_ids"][0] if rsk["control_ids"] else None
        tech_actions.append(
            {
                "action_id": f"ACT-{idx:03d}",
                "risk_id": rsk["id"],
                "check_id": primary_check,
                "gate_ids": rsk["gate_ids"],
                "owner": rsk["owner"],
                "due_date": rsk["due_date_str"],
                "action": rsk["technical_action"],
                "required_evidence_refs": rsk["evidence_refs"],
                "retest_condition": ex["retest_condition"] if ex else None,
                "status": "blocked" if rsk["blocked"] else "in_progress",
            }
        )

    alignment_discrepancies = []
    sync_rows = []
    expected_by_risk = {item["risk_id"]: item for item in exec_brief}
    tech_by_risk = {item["risk_id"]: item for item in tech_actions}

    supplied_exec = ctx["executive_statements"]
    supplied_tech = ctx["technical_tasks"]

    if supplied_exec is not None or supplied_tech is not None:
        exec_map = {s["risk_id"]: s for s in (supplied_exec or [])}
        tech_map = {t["risk_id"]: t for t in (supplied_tech or [])}
        all_sync_rids = sorted(set(expected_by_risk) | set(exec_map) | set(tech_map))
        for rid in all_sync_rids:
            exp = expected_by_risk.get(rid)
            se = exec_map.get(rid)
            st = tech_map.get(rid)
            row_issues = []
            if exp and not se:
                row_issues.append(f"Risk {rid} missing from executive_statements")
            if exp and not st:
                row_issues.append(f"Risk {rid} missing from technical_tasks")
            if se and not st:
                row_issues.append(f"Executive statement for {rid} has no matching technical task")
            if st and not se:
                row_issues.append(f"Technical task {st['task_id']} for {rid} is omitted from executive_statements")
            if se and st:
                if _norm_person(se["owner"]) != _norm_person(st["owner"]):
                    row_issues.append(f"Owner mismatch for {rid}: exec='{se['owner']}' vs tech='{st['owner']}'")
                if se["due_date"] != st["due_date"]:
                    row_issues.append(f"Due date mismatch for {rid}: exec={se['due_date']} vs tech={st['due_date']}")
                if sorted(se["gate_ids"]) != sorted(st["gate_ids"]):
                    row_issues.append(f"Gate mismatch for {rid}: exec={se['gate_ids']} vs tech={st['gate_ids']}")
            if se and exp:
                if se["residual_severity"] != exp["residual_severity"]:
                    row_issues.append(
                        f"Residual severity mismatch for {rid}: exec={se['residual_severity']} vs register={exp['residual_severity']}"
                    )
                if _norm_person(se["owner"]) != _norm_person(exp["owner"]):
                    row_issues.append(
                        f"Executive owner mismatch for {rid}: exec='{se['owner']}' vs register='{exp['owner']}'"
                    )
                if se["due_date"] != exp["due_date"]:
                    row_issues.append(
                        f"Executive due date mismatch for {rid}: exec={se['due_date']} vs register={exp['due_date']}"
                    )
                if se["expected_gate_decision"] != exp["gate_decision"]:
                    row_issues.append(
                        f"Gate decision mismatch for {rid}: exec expects '{se['expected_gate_decision']}' but evaluated '{exp['gate_decision']}'"
                    )
            if st and exp:
                if _norm_person(st["owner"]) != _norm_person(exp["owner"]):
                    row_issues.append(
                        f"Technical task owner mismatch for {rid}: tech='{st['owner']}' vs register='{exp['owner']}'"
                    )
                if st["due_date"] != exp["due_date"]:
                    row_issues.append(
                        f"Technical task due date mismatch for {rid}: tech={st['due_date']} vs register={exp['due_date']}"
                    )
            for issue in row_issues:
                alignment_discrepancies.append(issue)
                add_blocker("EXEC_TECH_ALIGNMENT_MISMATCH", issue)

            ref_obj = exp or {}
            sync_rows.append(
                [
                    rid,
                    ", ".join(ref_obj.get("gate_ids") or (se["gate_ids"] if se else st["gate_ids"])),
                    se["summary"] if se else "(Missing from executive brief)",
                    st["action"] if st else "(Missing from technical tasks)",
                    ref_obj.get("owner") or (se["owner"] if se else st["owner"]),
                    ref_obj.get("due_date") or (se["due_date"] if se else st["due_date"]),
                    "Yes" if not row_issues else "No",
                    "; ".join(row_issues) or "Aligned",
                ]
            )
    else:
        for rid, exp in sorted(expected_by_risk.items()):
            tk = tech_by_risk[rid]
            sync_rows.append(
                [
                    rid,
                    ", ".join(exp["gate_ids"]),
                    exp["residual_risk"],
                    tk["action"],
                    exp["owner"],
                    exp["due_date"],
                    "Yes",
                    "Aligned (derived from register)",
                ]
            )

    # If alignment failed for any risk, hold the associated migration gates as well.
    if alignment_discrepancies:
        for rid, rsk in risk_evals.items():
            if any(rid in msg for msg in alignment_discrepancies):
                for gid in rsk["gate_ids"]:
                    gate = gate_evals[gid]
                    reason = f"EXEC_TECH_ALIGNMENT_MISMATCH: risk {rid}"
                    if reason not in gate["blockers"]:
                        gate["blockers"].append(reason)
                    gate["decision"] = "held"

    # Compute exact Decimal summary metrics
    total_checks = len(check_evals)
    passed_checks = sum(1 for c in check_evals.values() if c["outcome"] == "passed")
    waived_checks = sum(1 for c in check_evals.values() if c["outcome"] == "waived_temporarily")
    nw_checks = [c for c in check_evals.values() if c["requirement_type"] == "non_waivable"]
    nw_passed = sum(1 for c in nw_checks if c["outcome"] == "passed")
    verified_ev = sum(1 for ref in ctx["evidence"] if _evaluate_evidence_ref(ref, ctx)["valid"])
    total_ev = len(ctx["evidence"])
    ready_gates = sum(1 for g in gate_evals.values() if g["decision"] != "held")
    total_gates = len(gate_evals)

    metrics = {
        "check_pass_rate_pct": format(_pct(passed_checks, total_checks), "f"),
        "check_satisfied_or_waived_pct": format(_pct(passed_checks + waived_checks, total_checks), "f"),
        "non_waivable_pass_rate_pct": format(_pct(nw_passed, len(nw_checks)), "f"),
        "evidence_verified_pct": format(_pct(verified_ev, total_ev), "f"),
        "gate_readiness_pct": format(_pct(ready_gates, total_gates), "f"),
        "counts": {
            "assets": len(ctx["assets"]),
            "trust_boundaries": len(ctx["boundaries"]),
            "risks": len(risk_evals),
            "checks": total_checks,
            "passed_checks": passed_checks,
            "waived_checks": waived_checks,
            "exceptions": len(exc_evals),
            "active_valid_exceptions": sum(1 for e in exc_evals.values() if e["valid_active"]),
            "gates_total": total_gates,
            "gates_held": sum(1 for g in gate_evals.values() if g["decision"] == "held"),
            "gates_conditional": sum(1 for g in gate_evals.values() if g["decision"] == "conditional_go"),
            "gates_approved": sum(1 for g in gate_evals.values() if g["decision"] == "approved"),
        },
    }

    held_gates = [gid for gid, g in gate_evals.items() if g["decision"] == "held"]
    status = "held" if (blocking_reasons or held_gates) else "ok"

    if status == "ok":
        cond_gates = [gid for gid, g in gate_evals.items() if g["decision"] == "conditional_go"]
        cond_note = f" ({len(cond_gates)} conditional on active time-bound exception(s))" if cond_gates else ""
        summary = (
            f"All {total_gates} migration gate(s) cleared for {ctx['diagram_version']}{cond_note}; "
            f"non-waivable checks 100% verified and executive residual risks aligned with technical actions."
        )
    else:
        summary = (
            f"Migration review held: {len(held_gates)} of {total_gates} gate(s) held "
            f"({', '.join(held_gates) or 'governance hold'}) due to {len(blocking_reasons)} blocking issue(s)."
        )

    # Build editable tables (sheet names <= 31 chars, Excel-safe)
    asset_boundary_rows = []
    for a in ctx["assets"].values():
        asset_boundary_rows.append(
            [
                "Asset",
                a["id"],
                a["name"],
                a["zone"],
                a["classification"],
                a["owner"],
                a["evidence_ref"],
            ]
        )
    for b in ctx["boundaries"].values():
        asset_boundary_rows.append(
            [
                "Trust Boundary",
                b["id"],
                b["name"],
                f"{b['from_zone']} -> {b['to_zone']}",
                "; ".join(b["controls"]),
                ", ".join(b["crossing_assets"]),
                b["evidence_ref"],
            ]
        )

    risk_rows = [
        [
            r["id"],
            r["title"],
            ", ".join(r["asset_ids"]),
            ", ".join(r["boundary_ids"]),
            r["business_impact"],
            r["inherent_severity"],
            "; ".join(r["controls"]),
            r["owner"],
            r["due_date_str"],
            f"{r['residual_severity']}: {r['residual_risk']}",
            ", ".join(r["evidence_refs"]),
            "blocked" if r["blocked"] else r["status"],
        ]
        for r in risk_evals.values()
    ]

    check_rows = [
        [
            c["id"],
            c["stage"],
            c["domain"],
            c["requirement_type"],
            c["title"],
            ", ".join(c["required_evidence_refs"]),
            "Verified" if c["evidence_valid"] else ", ".join(r["code"] for r in c["evidence_results"] if not r["valid"]),
            c["outcome"],
            c["active_exception_id"] or (", ".join(c["exception_ids"]) if c["exception_ids"] else "None"),
            c["owner"],
            c["due_date_str"],
        ]
        for c in check_evals.values()
    ]

    exc_rows = [
        [
            e["id"],
            e["check_id"],
            e["risk_id"],
            e["requirement_type"],
            e["approver"] or "(Missing)",
            e["expires_on_str"] or "(Missing)",
            e["compensating_control"] or "(Missing)",
            e["retest_condition"] or "(Missing)",
            e["evidence_ref"] or "(Missing)",
            e["evaluation_status"],
        ]
        for e in exc_evals.values()
    ]

    gate_rows = [
        [
            g["id"],
            g["name"],
            g["phase"],
            g["target_date_str"],
            g["architecture_version"],
            g["decision"],
            "; ".join(g["blockers"]) if g["blockers"] else ("; ".join(g["conditions"]) if g["conditions"] else "None"),
        ]
        for g in gate_evals.values()
    ]

    tables = [
        {
            "name": "Assets & Boundaries",
            "headers": [
                "Type",
                "ID",
                "Name",
                "Zone / Flow",
                "Classification / Controls",
                "Owner / Crossing Assets",
                "Evidence Ref",
            ],
            "rows": asset_boundary_rows,
        },
        {
            "name": "Risk Register",
            "headers": [
                "Risk ID",
                "Risk",
                "Assets",
                "Boundaries",
                "Business Impact",
                "Inherent",
                "Controls",
                "Owner",
                "Due Date",
                "Residual Risk",
                "Evidence Refs",
                "Status",
            ],
            "rows": risk_rows,
        },
        {
            "name": "DevSecOps Checks",
            "headers": [
                "Check ID",
                "Stage",
                "Domain",
                "Requirement Type",
                "Check Item",
                "Required Evidence",
                "Evidence Status",
                "Outcome",
                "Exception ID",
                "Owner",
                "Due Date",
            ],
            "rows": check_rows,
        },
        {
            "name": "Exceptions",
            "headers": [
                "Exception ID",
                "Check ID",
                "Risk ID",
                "Requirement Type",
                "Approver",
                "Expires On",
                "Compensating Control",
                "Retest Condition",
                "Approval Ref",
                "Status",
            ],
            "rows": exc_rows,
        },
        {
            "name": "Migration Gates",
            "headers": [
                "Gate ID",
                "Gate Name",
                "Phase",
                "Target Date",
                "Arch Version",
                "Decision",
                "Blockers / Conditions",
            ],
            "rows": gate_rows,
        },
        {
            "name": "Exec vs Tech Sync",
            "headers": [
                "Risk ID",
                "Gates",
                "Executive Residual Risk",
                "Technical Action",
                "Owner",
                "Due Date",
                "Aligned",
                "Verification Note",
            ],
            "rows": sync_rows,
        },
    ]

    return {
        "status": status,
        "summary": summary,
        "tables": tables,
        "findings": findings,
        "fictional": ctx["fictional"],
        "as_of": ctx["as_of_str"],
        "system_name": ctx["system_name"],
        "architecture": {
            "diagram_id": ctx["diagram_id"],
            "diagram_version": ctx["diagram_version"],
            "reviewed_diagram_version": ctx["reviewed_diagram_version"],
            "diagram_changed": diagram_changed,
            "drifted_components": sorted(drifted_components),
            "assets": list(ctx["assets"].values()),
            "trust_boundaries": list(ctx["boundaries"].values()),
        },
        "coverage": {
            "stages_covered": sorted(covered_stages),
            "missing_stages": missing_stages,
            "domains_covered": sorted(covered_domains),
            "missing_domains": missing_domains,
        },
        "metrics": metrics,
        "blocking_reasons": blocking_reasons,
        "migration_gates": {
            gid: {
                "name": g["name"],
                "phase": g["phase"],
                "target_date": g["target_date_str"],
                "architecture_version": g["architecture_version"],
                "decision": g["decision"],
                "blockers": g["blockers"],
                "conditions": g["conditions"],
            }
            for gid, g in gate_evals.items()
        },
        "checks": {
            cid: {
                "stage": c["stage"],
                "domain": c["domain"],
                "requirement_type": c["requirement_type"],
                "outcome": c["outcome"],
                "blocks_gate": c["blocks_gate"],
                "blocker_codes": c["blocker_codes"],
                "active_exception_id": c["active_exception_id"],
                "required_evidence_refs": c["required_evidence_refs"],
            }
            for cid, c in check_evals.items()
        },
        "exceptions": {
            eid: {
                "check_id": e["check_id"],
                "risk_id": e["risk_id"],
                "requirement_type": e["requirement_type"],
                "approver": e["approver"],
                "expires_on": e["expires_on_str"],
                "compensating_control": e["compensating_control"],
                "retest_condition": e["retest_condition"],
                "evidence_ref": e["evidence_ref"],
                "valid_active": e["valid_active"],
                "expired": e["expired"],
                "evaluation_status": e["evaluation_status"],
                "issues": e["issues"],
            }
            for eid, e in exc_evals.items()
        },
        "risks": {
            rid: {
                "title": r["title"],
                "asset_ids": r["asset_ids"],
                "boundary_ids": r["boundary_ids"],
                "business_impact": r["business_impact"],
                "inherent_severity": r["inherent_severity"],
                "residual_severity": r["residual_severity"],
                "residual_risk": r["residual_risk"],
                "owner": r["owner"],
                "due_date": r["due_date_str"],
                "evidence_refs": r["evidence_refs"],
                "gate_ids": r["gate_ids"],
                "status": r["status"],
                "blocked": r["blocked"],
                "blocker_codes": r["blocker_codes"],
                "active_exception_id": r["active_exception_id"],
            }
            for rid, r in risk_evals.items()
        },
        "executive_residual_risks": exec_brief,
        "technical_action_list": tech_actions,
        "alignment": {
            "aligned": len(alignment_discrepancies) == 0,
            "discrepancies": alignment_discrepancies,
            "tracked_risk_ids": [item["risk_id"] for item in exec_brief],
        },
    }
