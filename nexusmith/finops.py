"""Five-year infrastructure TCO and FinOps comparison engine.

Pure Python analytical module with exact Decimal calculations and independent
Fraction-based reconciliation. No external calls or filesystem I/O.
"""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction

from .brief import phrase, require

COST_CATEGORIES = (
    "compute",
    "storage",
    "network",
    "backup",
    "license",
    "migration_parallel",
    "facility_maintenance_ops",
)
ENVIRONMENTS = ("aws", "azure", "gcp", "oci", "onprem", "hybrid")
CORE_ENVIRONMENTS = ("aws", "azure", "gcp", "oci", "onprem")
PRICE_BASES = ("fictional", "actual")
DRIVERS = (
    "fixed",
    "utilization",
    "egress",
    "growth",
    "utilization_and_growth",
    "egress_and_growth",
)
ACCOUNTING_BASES = ("opex", "capex", "depreciation", "lease", "one_time")

_DECIMAL_RE = re.compile(r"^-?[0-9]+(?:\.[0-9]+)?$")
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def _parse_decimal(value, code="INVALID_DECIMAL", path="", *, allow_none=False):
    if value is None:
        require(allow_none, code, path)
        return None
    if type(value) is int:
        return Decimal(value)
    require(
        isinstance(value, str)
        and len(value) <= 32
        and bool(_DECIMAL_RE.fullmatch(value)),
        code,
        path,
    )
    try:
        parsed = Decimal(value)
    except InvalidOperation:
        require(False, code, path)
    require(parsed.is_finite(), code, path)
    return parsed


def _check_date(value, code="INVALID_DATE", path=""):
    require(isinstance(value, str) and bool(_DATE_RE.fullmatch(value)), code, path)
    year, month, day = (int(part) for part in value.split("-"))
    require(1900 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31, code, path)
    # Validate calendar date strictly using stdlib date.
    from datetime import date

    try:
        date(year, month, day)
    except ValueError:
        require(False, code, path)
    return value


def _check_currency(value, path=""):
    require(isinstance(value, str) and bool(_CURRENCY_RE.fullmatch(value)), "INVALID_CURRENCY", path)
    return value


def _check_bool(value, code="INVALID_FINOPS_INPUT", path=""):
    require(type(value) is bool, code, path)
    return value


def _fmt_decimal(value, places=2):
    if value is None:
        return None
    quant = Decimal(1) if places == 0 else Decimal("1." + "0" * places)
    return format(value.quantize(quant, rounding=ROUND_HALF_UP), "f")


def _table_number(value, places=2):
    if value is None:
        return "Unverified"
    quant = Decimal(1) if places == 0 else Decimal("1." + "0" * places)
    rounded = value.quantize(quant, rounding=ROUND_HALF_UP)
    if rounded == rounded.to_integral_value():
        return int(rounded)
    return float(rounded)


def _exact_str(value):
    if value is None:
        return None
    normalized = value.normalize()
    if normalized == 0:
        return "0"
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _money_places(currency):
    return 0 if currency == "JPY" else 2


def example():
    """Return a synthetic, JSON-safe 5-year TCO & FinOps comparison input."""
    fx_date = "2026-12-01"

    def pricing(catalog, currency, terms, basis="fictional"):
        return {
            "catalog_version": catalog,
            "retrieved_date": "2026-12-15",
            "currency": currency,
            "discount_terms": terms,
            "price_basis": basis,
        }

    def item(
        item_id,
        category,
        label,
        driver,
        quantity,
        unit,
        periods,
        unit_price,
        price_meta,
        *,
        discount_rate="0",
        elasticity="0",
        egress_share="0",
        active_years=None,
        accounting_basis="opex",
        coverage_key=None,
        asset_id=None,
    ):
        return {
            "id": item_id,
            "category": category,
            "label": label,
            "driver": driver,
            "quantity": quantity,
            "unit": unit,
            "periods_per_year": periods,
            "unit_price": unit_price,
            "discount_rate": discount_rate,
            "utilization_elasticity": elasticity,
            "egress_share": egress_share,
            "active_years": list(active_years or [1, 2, 3, 4, 5]),
            "accounting_basis": accounting_basis,
            "coverage_key": coverage_key or f"{category}_primary",
            "asset_id": asset_id,
            "pricing": price_meta,
        }

    aws_p = pricing("fictional-aws-2026.12", "USD", "Fictional 3-year Savings Plan 25% compute")
    aws_std = pricing("fictional-aws-2026.12", "USD", "Fictional on-demand list")
    azure_p = pricing("fictional-azure-2026.12", "USD", "Fictional 3-year Reserved 24% compute")
    azure_std = pricing("fictional-azure-2026.12", "USD", "Fictional pay-as-you-go list")
    gcp_p = pricing("fictional-gcp-2026.12", "USD", "Fictional 3-year CUD 26% compute")
    gcp_std = pricing("fictional-gcp-2026.12", "USD", "Fictional standard list")
    oci_p = pricing("fictional-oci-2026.12", "USD", "Fictional Universal Credits 20% commit")
    oci_std = pricing("fictional-oci-2026.12", "USD", "Fictional standard list with low egress")
    onprem_p = pricing("fictional-onprem-quote-2026.12", "JPY", "Fictional 5-year vendor maintenance bundle")
    hybrid_jpy = pricing("fictional-onprem-quote-2026.12", "JPY", "Fictional on-prem core bundle")
    hybrid_usd = pricing("fictional-aws-2026.12", "USD", "Fictional cloud burst & DR Savings Plan 20%")

    return {
        "fictional": True,
        "as_of": "2026-12-27",
        "baseline": {
            "workload": "Fictional core commerce & analytics workload",
            "region": "Tokyo Metro (ap-northeast-1 / Japan East / asia-northeast1 / ap-tokyo-1 / Tokyo DC)",
            "horizon_years": 5,
            "base_currency": "JPY",
            "tax": "excluding",
            "annual_growth_rate": "0.10",
            "performance": {
                "peak_rps": 1200,
                "p95_latency_ms": 120,
                "compute_vcpu": 64,
                "memory_gb": 256,
                "storage_tb": "40",
                "monthly_egress_tb": "20",
                "utilization_rate": "0.70",
            },
            "availability_target": "99.95%",
            "recovery": {
                "rto_minutes": 30,
                "rpo_minutes": 5,
            },
        },
        "exchange_rates": {
            "USD": {
                "rate": "150.00",
                "as_of": fx_date,
                "source": "Fictional FX baseline assumption (1 USD = 150.00 JPY)",
            }
        },
        "budget_controls": {
            "annual_budget_limit": "32000000",
            "five_year_budget_limit": "150000000",
            "warning_threshold_pct": "0.85",
            "anomaly_spike_pct": "0.20",
            "detection_cadence": "Daily billing export and weekly FinOps review",
            "escalation_owner": "FinOps Lead (F10)",
        },
        "allocations": [
            {
                "department": "Commerce Operations",
                "cost_center": "CC-101",
                "share": "0.55",
                "allocation_basis": "Active vCPU-hours and API transaction volume",
                "owner": "Commerce Engineering Lead",
            },
            {
                "department": "Data & Analytics",
                "cost_center": "CC-202",
                "share": "0.30",
                "allocation_basis": "Managed storage TB and analytics egress share",
                "owner": "Data Platform Lead",
            },
            {
                "department": "Shared Security & SRE",
                "cost_center": "CC-303",
                "share": "0.15",
                "allocation_basis": "Shared platform reliability and security baseline",
                "owner": "SRE Manager (F09)",
            },
        ],
        "optimization_owners": [
            {
                "lever_id": "OPT-01",
                "area": "Compute commitments & rightsizing",
                "target_metric": "Compute utilization >= 75%",
                "trigger_condition": "30-day average utilization < 55%",
                "owner": "FinOps Specialist (F10)",
                "review_cadence": "Monthly",
                "action": "Rightsize node pools and rebalance 3-year commitments",
            },
            {
                "lever_id": "OPT-02",
                "area": "Egress & CDN cache efficiency",
                "target_metric": "Origin egress <= 20 TB/month",
                "trigger_condition": "Monthly egress > 20% above forecast",
                "owner": "Network Architect (F07)",
                "review_cadence": "Biweekly",
                "action": "Tune CDN cache TTL and private peering routes",
            },
            {
                "lever_id": "OPT-03",
                "area": "Storage tiering & backup retention",
                "target_metric": "Cold tier share >= 40%",
                "trigger_condition": "Hot storage growth > 15% QoQ",
                "owner": "Platform Engineer (F08)",
                "review_cadence": "Monthly",
                "action": "Enforce lifecycle policies and prune stale snapshots",
            },
            {
                "lever_id": "OPT-04",
                "area": "License & hardware lifecycle governance",
                "target_metric": "Zero unbudgeted true-up or overdue refresh",
                "trigger_condition": "License utilization < 80% or refresh < 12 months away",
                "owner": "Infrastructure Cost Analyst (F11)",
                "review_cadence": "Quarterly",
                "action": "Reclaim unused seats and confirm hardware refresh quotes",
            },
        ],
        "sensitivity_scenarios": [
            {
                "id": "SENS-EGRESS-2X",
                "name": "High external data transfer (2.0x egress)",
                "egress_tb": "40",
                "utilization_rate": "0.70",
            },
            {
                "id": "SENS-UTIL-HIGH",
                "name": "High sustained utilization (95%)",
                "egress_tb": "20",
                "utilization_rate": "0.95",
            },
            {
                "id": "SENS-UTIL-LOW",
                "name": "Low utilization (40%)",
                "egress_tb": "20",
                "utilization_rate": "0.40",
            },
        ],
        "options": [
            {
                "id": "OPT-AWS",
                "name": "AWS Multi-AZ Managed",
                "environment": "aws",
                "architecture": "EKS + Multi-AZ Managed DB + S3 + CloudFront (ap-northeast-1)",
                "region": "ap-northeast-1",
                "constraints": [
                    "Internet and cross-AZ data transfer charges scale rapidly with egress",
                    "3-year Savings Plan commitment reduces flexibility if workload shrinks",
                ],
                "non_comparable_items": [
                    {
                        "item": "AWS Enterprise Support SLA service credits",
                        "reason": "Contractual credit remedies excluded from direct TCO comparison",
                        "material": False,
                    }
                ],
                "equipment_assets": [],
                "cost_items": [
                    item("AWS-COMP-01", "compute", "EKS & managed DB compute", "utilization_and_growth", "64", "vCPU-month", 12, "90.00", aws_p, discount_rate="0.25", elasticity="0.80"),
                    item("AWS-STOR-01", "storage", "Block & object storage", "growth", "40", "TB-month", 12, "45.00", aws_std),
                    item("AWS-NET-01", "network", "Internet & cross-AZ egress", "egress_and_growth", "1", "TB-egress", 12, "105.00", aws_std, egress_share="1"),
                    item("AWS-BKP-01", "backup", "Cross-region snapshots & DR", "growth", "25", "TB-month", 12, "25.00", aws_std),
                    item("AWS-LIC-01", "license", "Managed DB & security add-ons", "fixed", "1", "bundle-year", 1, "12000.00", aws_std),
                    item("AWS-MIG-01", "migration_parallel", "Migration tooling & Y1 parallel run", "fixed", "1", "program", 1, "38000.00", aws_std, active_years=[1], accounting_basis="one_time"),
                    item("AWS-OPS-01", "facility_maintenance_ops", "Cloud support plan & SRE tooling", "fixed", "1", "plan-year", 1, "20000.00", aws_std),
                ],
            },
            {
                "id": "OPT-AZURE",
                "name": "Azure Japan East Managed",
                "environment": "azure",
                "architecture": "AKS + Azure SQL MI + Blob + Front Door (Japan East)",
                "region": "japaneast",
                "constraints": [
                    "Hybrid Benefit assumptions require existing Software Assurance verification",
                    "Regional quota approval required for peak GPU or specialized SKU expansion",
                ],
                "non_comparable_items": [
                    {
                        "item": "Existing Microsoft EA bundle discounts outside workload scope",
                        "reason": "Enterprise-wide contract rebates not attributable to single workload",
                        "material": False,
                    }
                ],
                "equipment_assets": [],
                "cost_items": [
                    item("AZ-COMP-01", "compute", "AKS & SQL MI compute", "utilization_and_growth", "64", "vCPU-month", 12, "94.00", azure_p, discount_rate="0.24", elasticity="0.80"),
                    item("AZ-STOR-01", "storage", "Managed disks & Blob storage", "growth", "40", "TB-month", 12, "44.00", azure_std),
                    item("AZ-NET-01", "network", "Public egress & zone transfer", "egress_and_growth", "1", "TB-egress", 12, "95.00", azure_std, egress_share="1"),
                    item("AZ-BKP-01", "backup", "Geo-redundant backup vault", "growth", "25", "TB-month", 12, "24.00", azure_std),
                    item("AZ-LIC-01", "license", "SQL MI & Defender licenses", "fixed", "1", "bundle-year", 1, "14000.00", azure_std),
                    item("AZ-MIG-01", "migration_parallel", "Migration & Y1 parallel operation", "fixed", "1", "program", 1, "40000.00", azure_std, active_years=[1], accounting_basis="one_time"),
                    item("AZ-OPS-01", "facility_maintenance_ops", "Azure support & operations tooling", "fixed", "1", "plan-year", 1, "21000.00", azure_std),
                ],
            },
            {
                "id": "OPT-GCP",
                "name": "GCP Tokyo Regional Managed",
                "environment": "gcp",
                "architecture": "GKE + Cloud SQL HA + Cloud Storage + Cloud CDN (asia-northeast1)",
                "region": "asia-northeast1",
                "constraints": [
                    "Committed Use Discounts are region- and machine-family scoped",
                    "Analytics pipeline integration assumes BigQuery/GCS data residency in Tokyo",
                ],
                "non_comparable_items": [
                    {
                        "item": "Sustained-use automatic discount variability",
                        "reason": "Dynamic workload patterns modeled with fixed CUD assumption only",
                        "material": False,
                    }
                ],
                "equipment_assets": [],
                "cost_items": [
                    item("GCP-COMP-01", "compute", "GKE & Cloud SQL HA compute", "utilization_and_growth", "64", "vCPU-month", 12, "88.00", gcp_p, discount_rate="0.26", elasticity="0.80"),
                    item("GCP-STOR-01", "storage", "Persistent disk & GCS storage", "growth", "40", "TB-month", 12, "42.00", gcp_std),
                    item("GCP-NET-01", "network", "Premium tier egress", "egress_and_growth", "1", "TB-egress", 12, "100.00", gcp_std, egress_share="1"),
                    item("GCP-BKP-01", "backup", "Multi-region backup & DR", "growth", "25", "TB-month", 12, "23.00", gcp_std),
                    item("GCP-LIC-01", "license", "Security Command Center & DB add-ons", "fixed", "1", "bundle-year", 1, "11000.00", gcp_std),
                    item("GCP-MIG-01", "migration_parallel", "Migration & Y1 parallel run", "fixed", "1", "program", 1, "36000.00", gcp_std, active_years=[1], accounting_basis="one_time"),
                    item("GCP-OPS-01", "facility_maintenance_ops", "GCP support & SRE tooling", "fixed", "1", "plan-year", 1, "19500.00", gcp_std),
                ],
            },
            {
                "id": "OPT-OCI",
                "name": "OCI Tokyo Low-Egress",
                "environment": "oci",
                "architecture": "OKE + Managed DB + Object Storage + FastConnect (ap-tokyo-1)",
                "region": "ap-tokyo-1",
                "constraints": [
                    "Smaller third-party SaaS ecosystem in region compared to hyperscalers",
                    "Team requires OCI IAM and networking upskilling before cutover",
                ],
                "non_comparable_items": [
                    {
                        "item": "Oracle BYOL license portability terms",
                        "reason": "Assumes greenfield license pricing rather than legacy ULA credits",
                        "material": False,
                    }
                ],
                "equipment_assets": [],
                "cost_items": [
                    item("OCI-COMP-01", "compute", "OKE & managed DB compute", "utilization_and_growth", "64", "vCPU-month", 12, "76.00", oci_p, discount_rate="0.20", elasticity="0.75"),
                    item("OCI-STOR-01", "storage", "Block volumes & Object Storage", "growth", "40", "TB-month", 12, "38.00", oci_std),
                    item("OCI-NET-01", "network", "Outbound data transfer (low egress)", "egress_and_growth", "1", "TB-egress", 12, "25.00", oci_std, egress_share="1"),
                    item("OCI-BKP-01", "backup", "Cross-region object backup", "growth", "25", "TB-month", 12, "20.00", oci_std),
                    item("OCI-LIC-01", "license", "Database & security subscriptions", "fixed", "1", "bundle-year", 1, "13500.00", oci_std),
                    item("OCI-MIG-01", "migration_parallel", "Migration, training & Y1 parallel run", "fixed", "1", "program", 1, "44000.00", oci_std, active_years=[1], accounting_basis="one_time"),
                    item("OCI-OPS-01", "facility_maintenance_ops", "OCI support & SRE tooling", "fixed", "1", "plan-year", 1, "18500.00", oci_std),
                ],
            },
            {
                "id": "OPT-ONPREM",
                "name": "On-Premises Tokyo Colocation",
                "environment": "onprem",
                "architecture": "Dual-rack virtualization cluster + NVMe SAN + Offsite DR rack",
                "region": "Tokyo Colocation DC",
                "constraints": [
                    "12-16 week hardware procurement lead time limits rapid burst scaling",
                    "Fixed capacity cannot scale down when utilization drops",
                ],
                "non_comparable_items": [
                    {
                        "item": "Physical DC real-estate opportunity cost and power tariff volatility",
                        "reason": "Colocation rate fixed in fictional contract; market power surcharges excluded",
                        "material": False,
                    }
                ],
                "equipment_assets": [
                    {
                        "asset_id": "ONPREM-CL-01",
                        "name": "Primary Compute & NVMe Storage Cluster",
                        "lifecycle_years": 4,
                        "initial_purchase_year": 1,
                        "planned_refresh_year": 5,
                        "replacement_cost": "24000000",
                        "currency": "JPY",
                        "included_in_cost_items": True,
                    }
                ],
                "cost_items": [
                    item("OP-COMP-01", "compute", "Initial compute & virtualization hardware", "fixed", "1", "cluster", 1, "28000000", onprem_p, active_years=[1], accounting_basis="capex", coverage_key="hw_initial_compute", asset_id="ONPREM-CL-01"),
                    item("OP-STOR-01", "storage", "NVMe SAN expansion shelves", "growth", "1", "expansion-year", 1, "2400000", onprem_p),
                    item("OP-NET-01", "network", "Dedicated 10G colocation transit", "fixed", "1", "circuit-year", 1, "3200000", onprem_p),
                    item("OP-BKP-01", "backup", "Offsite DR replication & immutable appliance", "fixed", "1", "dr-year", 1, "2800000", onprem_p),
                    item("OP-LIC-01", "license", "Hypervisor, DB & security licenses", "fixed", "1", "license-year", 1, "4600000", onprem_p),
                    item("OP-MIG-01", "migration_parallel", "Rack build-out & Y1 parallel cutover", "fixed", "1", "program", 1, "7000000", onprem_p, active_years=[1], accounting_basis="one_time"),
                    item("OP-OPS-01", "facility_maintenance_ops", "Colocation power, cooling, HW maintenance & ops", "fixed", "1", "ops-year", 1, "8200000", onprem_p, coverage_key="dc_facility_ops"),
                    item("OP-REF-01", "facility_maintenance_ops", "Year-5 cluster hardware refresh", "fixed", "1", "refresh", 1, "24000000", onprem_p, active_years=[5], accounting_basis="capex", coverage_key="hw_refresh_cluster", asset_id="ONPREM-CL-01"),
                ],
            },
            {
                "id": "OPT-HYBRID",
                "name": "Hybrid On-Prem Core + AWS Burst/DR",
                "environment": "hybrid",
                "architecture": "On-prem transactional core + AWS elastic analytics/burst & offsite DR",
                "region": "Tokyo DC + ap-northeast-1",
                "constraints": [
                    "Requires dual operating model and dedicated Direct Connect circuit",
                    "Cross-environment IAM and data synchronization increase operational complexity",
                ],
                "non_comparable_items": [
                    {
                        "item": "Dual-stack organizational context-switching overhead",
                        "reason": "Qualitative engineering friction noted outside direct labor line",
                        "material": False,
                    }
                ],
                "equipment_assets": [
                    {
                        "asset_id": "HYB-CORE-01",
                        "name": "On-Prem Core Transactional Nodes",
                        "lifecycle_years": 4,
                        "initial_purchase_year": 1,
                        "planned_refresh_year": 5,
                        "replacement_cost": "13000000",
                        "currency": "JPY",
                        "included_in_cost_items": True,
                    }
                ],
                "cost_items": [
                    item("HYB-COMP-01", "compute", "On-prem core nodes acquisition", "fixed", "1", "cluster", 1, "15000000", hybrid_jpy, active_years=[1], accounting_basis="capex", coverage_key="hybrid_core_hw", asset_id="HYB-CORE-01"),
                    item("HYB-COMP-02", "compute", "AWS elastic analytics & burst compute", "utilization_and_growth", "28", "vCPU-month", 12, "88.00", hybrid_usd, discount_rate="0.20", elasticity="0.90", coverage_key="hybrid_cloud_burst"),
                    item("HYB-STOR-01", "storage", "Hybrid SAN + S3 analytics lake", "growth", "24", "TB-month", 12, "40.00", hybrid_usd),
                    item("HYB-NET-01", "network", "Direct Connect & cloud-bound egress", "egress_and_growth", "1", "TB-egress", 12, "75.00", hybrid_usd, egress_share="0.45"),
                    item("HYB-BKP-01", "backup", "AWS S3 immutable DR vault", "growth", "25", "TB-month", 12, "22.00", hybrid_usd),
                    item("HYB-LIC-01", "license", "Hybrid DB & security licenses", "fixed", "1", "license-year", 1, "3400000", hybrid_jpy),
                    item("HYB-MIG-01", "migration_parallel", "Interconnect setup & phased parallel run", "fixed", "1", "program", 1, "6500000", hybrid_jpy, active_years=[1], accounting_basis="one_time"),
                    item("HYB-OPS-01", "facility_maintenance_ops", "Colocation rack, maintenance & hybrid SRE", "fixed", "1", "ops-year", 1, "6200000", hybrid_jpy, coverage_key="hybrid_facility_ops"),
                    item("HYB-REF-01", "facility_maintenance_ops", "Year-5 core node hardware refresh", "fixed", "1", "refresh", 1, "13000000", hybrid_jpy, active_years=[5], accounting_basis="capex", coverage_key="hybrid_core_refresh", asset_id="HYB-CORE-01"),
                ],
            },
        ],
    }


def _validate_and_parse(data):
    require(isinstance(data, dict), "INVALID_FINOPS_INPUT", "root")
    require(type(data.get("fictional")) is bool, "INVALID_FINOPS_INPUT", "fictional")
    as_of = _check_date(data.get("as_of"), "INVALID_DATE", "as_of")

    baseline = data.get("baseline")
    require(isinstance(baseline, dict), "INVALID_BASELINE", "baseline")
    require(phrase(baseline.get("workload"), 200), "INVALID_BASELINE", "baseline.workload")
    require(phrase(baseline.get("region"), 200), "INVALID_BASELINE", "baseline.region")
    require(type(baseline.get("horizon_years")) is int and baseline["horizon_years"] == 5, "INVALID_HORIZON", "baseline.horizon_years")
    base_currency = _check_currency(baseline.get("base_currency"), "baseline.base_currency")
    tax = baseline.get("tax")
    require(tax in ("excluding", "including"), "INVALID_TAX", "baseline.tax")
    growth_rate = _parse_decimal(baseline.get("annual_growth_rate"), "INVALID_GROWTH_RATE", "baseline.annual_growth_rate")
    require(Decimal(0) <= growth_rate <= Decimal(5), "INVALID_GROWTH_RATE", "baseline.annual_growth_rate")
    require(phrase(baseline.get("availability_target"), 40), "INVALID_BASELINE", "baseline.availability_target")

    perf = baseline.get("performance")
    require(isinstance(perf, dict), "INVALID_BASELINE", "baseline.performance")
    for k in ("peak_rps", "p95_latency_ms", "compute_vcpu", "memory_gb"):
        require(type(perf.get(k)) is int and perf[k] > 0, "INVALID_BASELINE", f"baseline.performance.{k}")
    storage_tb = _parse_decimal(perf.get("storage_tb"), "INVALID_BASELINE", "baseline.performance.storage_tb")
    egress_tb = _parse_decimal(perf.get("monthly_egress_tb"), "INVALID_BASELINE", "baseline.performance.monthly_egress_tb")
    util_rate = _parse_decimal(perf.get("utilization_rate"), "INVALID_BASELINE", "baseline.performance.utilization_rate")
    require(storage_tb > 0, "INVALID_BASELINE", "baseline.performance.storage_tb")
    require(egress_tb >= 0, "INVALID_BASELINE", "baseline.performance.monthly_egress_tb")
    require(Decimal(0) < util_rate <= Decimal(1), "INVALID_BASELINE", "baseline.performance.utilization_rate")

    recovery = baseline.get("recovery")
    require(isinstance(recovery, dict), "INVALID_BASELINE", "baseline.recovery")
    for k in ("rto_minutes", "rpo_minutes"):
        require(type(recovery.get(k)) is int and recovery[k] >= 0, "INVALID_BASELINE", f"baseline.recovery.{k}")

    # Exchange rates: keep missing/None rates as hold conditions rather than hard crashes,
    # while rejecting structurally invalid rates (e.g. <= 0 or bad types).
    raw_fx = data.get("exchange_rates")
    require(isinstance(raw_fx, dict), "INVALID_FX_RATES", "exchange_rates")
    fx_map = {base_currency: {"rate": Decimal(1), "as_of": as_of, "source": "Base currency identity", "complete": True}}
    for code, entry in raw_fx.items():
        _check_currency(code, f"exchange_rates.{code}")
        require(isinstance(entry, dict), "INVALID_FX_RATES", f"exchange_rates.{code}")
        rate = _parse_decimal(entry.get("rate"), "INVALID_FX_RATE", f"exchange_rates.{code}.rate", allow_none=True)
        if rate is not None:
            require(rate > 0, "INVALID_FX_RATE", f"exchange_rates.{code}.rate")
        fx_as_of = entry.get("as_of")
        if fx_as_of is not None:
            _check_date(fx_as_of, "INVALID_DATE", f"exchange_rates.{code}.as_of")
        fx_source = entry.get("source")
        if fx_source is not None:
            require(phrase(fx_source, 200), "INVALID_FX_RATES", f"exchange_rates.{code}.source")
        fx_map[code] = {
            "rate": rate,
            "as_of": fx_as_of,
            "source": fx_source,
            "complete": rate is not None and bool(fx_as_of) and bool(fx_source),
        }

    # Budget controls
    budget = data.get("budget_controls")
    require(isinstance(budget, dict), "INVALID_BUDGET_CONTROLS", "budget_controls")
    annual_limit = _parse_decimal(budget.get("annual_budget_limit"), "INVALID_BUDGET_CONTROLS", "budget_controls.annual_budget_limit")
    five_year_limit = _parse_decimal(budget.get("five_year_budget_limit"), "INVALID_BUDGET_CONTROLS", "budget_controls.five_year_budget_limit")
    warn_pct = _parse_decimal(budget.get("warning_threshold_pct"), "INVALID_BUDGET_CONTROLS", "budget_controls.warning_threshold_pct")
    spike_pct = _parse_decimal(budget.get("anomaly_spike_pct"), "INVALID_BUDGET_CONTROLS", "budget_controls.anomaly_spike_pct")
    require(annual_limit > 0 and five_year_limit > 0, "INVALID_BUDGET_CONTROLS", "budget_controls")
    require(Decimal(0) < warn_pct <= Decimal(1), "INVALID_BUDGET_CONTROLS", "budget_controls.warning_threshold_pct")
    require(Decimal(0) < spike_pct <= Decimal(5), "INVALID_BUDGET_CONTROLS", "budget_controls.anomaly_spike_pct")
    require(phrase(budget.get("detection_cadence"), 160), "INVALID_BUDGET_CONTROLS", "budget_controls.detection_cadence")
    require(phrase(budget.get("escalation_owner"), 120), "INVALID_BUDGET_CONTROLS", "budget_controls.escalation_owner")

    # Department allocations
    allocs = data.get("allocations")
    require(isinstance(allocs, list) and len(allocs) >= 1, "INVALID_ALLOCATIONS", "allocations")
    parsed_allocs = []
    seen_depts = set()
    share_sum = Decimal(0)
    for idx, row in enumerate(allocs):
        require(isinstance(row, dict), "INVALID_ALLOCATIONS", f"allocations[{idx}]")
        dept = row.get("department")
        require(phrase(dept, 100) and dept not in seen_depts, "INVALID_ALLOCATIONS", f"allocations[{idx}].department")
        seen_depts.add(dept)
        require(phrase(row.get("cost_center"), 40), "INVALID_ALLOCATIONS", f"allocations[{idx}].cost_center")
        require(phrase(row.get("allocation_basis"), 160), "INVALID_ALLOCATIONS", f"allocations[{idx}].allocation_basis")
        require(phrase(row.get("owner"), 100), "INVALID_ALLOCATIONS", f"allocations[{idx}].owner")
        share = _parse_decimal(row.get("share"), "INVALID_ALLOCATIONS", f"allocations[{idx}].share")
        require(Decimal(0) < share <= Decimal(1), "INVALID_ALLOCATIONS", f"allocations[{idx}].share")
        share_sum += share
        parsed_allocs.append(
            {
                "department": dept,
                "cost_center": row["cost_center"],
                "share": share,
                "allocation_basis": row["allocation_basis"],
                "owner": row["owner"],
            }
        )
    require(share_sum == Decimal(1), "INVALID_ALLOCATION_SUM", "allocations")

    # Optimization owners
    levers = data.get("optimization_owners")
    require(isinstance(levers, list) and len(levers) >= 1, "INVALID_OPTIMIZATION_OWNERS", "optimization_owners")
    seen_levers = set()
    for idx, lever in enumerate(levers):
        require(isinstance(lever, dict), "INVALID_OPTIMIZATION_OWNERS", f"optimization_owners[{idx}]")
        lid = lever.get("lever_id")
        require(phrase(lid, 40) and lid not in seen_levers, "INVALID_OPTIMIZATION_OWNERS", f"optimization_owners[{idx}].lever_id")
        seen_levers.add(lid)
        for field in ("area", "target_metric", "trigger_condition", "owner", "review_cadence", "action"):
            require(phrase(lever.get(field), 200), "INVALID_OPTIMIZATION_OWNERS", f"optimization_owners[{idx}].{field}")

    # Sensitivity scenarios
    raw_sens = data.get("sensitivity_scenarios", [])
    require(isinstance(raw_sens, list), "INVALID_SENSITIVITY", "sensitivity_scenarios")
    parsed_sens = []
    seen_sens = set()
    for idx, sc in enumerate(raw_sens):
        require(isinstance(sc, dict), "INVALID_SENSITIVITY", f"sensitivity_scenarios[{idx}]")
        sid = sc.get("id")
        require(phrase(sid, 40) and sid not in seen_sens, "INVALID_SENSITIVITY", f"sensitivity_scenarios[{idx}].id")
        seen_sens.add(sid)
        require(phrase(sc.get("name"), 140), "INVALID_SENSITIVITY", f"sensitivity_scenarios[{idx}].name")
        sc_egress = _parse_decimal(sc.get("egress_tb"), "INVALID_SENSITIVITY", f"sensitivity_scenarios[{idx}].egress_tb")
        sc_util = _parse_decimal(sc.get("utilization_rate"), "INVALID_SENSITIVITY", f"sensitivity_scenarios[{idx}].utilization_rate")
        require(sc_egress >= 0, "INVALID_SENSITIVITY", f"sensitivity_scenarios[{idx}].egress_tb")
        require(Decimal(0) < sc_util <= Decimal(1), "INVALID_SENSITIVITY", f"sensitivity_scenarios[{idx}].utilization_rate")
        fx_mult = _parse_decimal(sc.get("fx_multiplier", "1"), "INVALID_SENSITIVITY", f"sensitivity_scenarios[{idx}].fx_multiplier")
        require(fx_mult > 0, "INVALID_SENSITIVITY", f"sensitivity_scenarios[{idx}].fx_multiplier")
        parsed_sens.append(
            {
                "id": sid,
                "name": sc["name"],
                "egress_tb": sc_egress,
                "utilization_rate": sc_util,
                "fx_multiplier": fx_mult,
            }
        )

    # Options
    raw_options = data.get("options")
    require(isinstance(raw_options, list) and len(raw_options) >= 1, "INVALID_OPTIONS", "options")
    seen_opt_ids = set()
    parsed_options = []
    for oidx, opt in enumerate(raw_options):
        require(isinstance(opt, dict), "INVALID_OPTION", f"options[{oidx}]")
        oid = opt.get("id")
        require(phrase(oid, 40) and oid not in seen_opt_ids, "INVALID_OPTION", f"options[{oidx}].id")
        seen_opt_ids.add(oid)
        require(phrase(opt.get("name"), 120), "INVALID_OPTION", f"options[{oidx}].name")
        env = opt.get("environment")
        require(env in ENVIRONMENTS, "INVALID_ENVIRONMENT", f"options[{oidx}].environment")
        require(phrase(opt.get("architecture"), 240), "INVALID_OPTION", f"options[{oidx}].architecture")
        require(phrase(opt.get("region"), 120), "INVALID_OPTION", f"options[{oidx}].region")
        constraints = opt.get("constraints", [])
        require(isinstance(constraints, list) and all(phrase(c, 240) for c in constraints), "INVALID_OPTION", f"options[{oidx}].constraints")

        non_comp = opt.get("non_comparable_items", [])
        require(isinstance(non_comp, list), "INVALID_OPTION", f"options[{oidx}].non_comparable_items")
        for nidx, nc in enumerate(non_comp):
            require(
                isinstance(nc, dict)
                and phrase(nc.get("item"), 160)
                and phrase(nc.get("reason"), 240)
                and type(nc.get("material")) is bool,
                "INVALID_OPTION",
                f"options[{oidx}].non_comparable_items[{nidx}]",
            )

        assets = opt.get("equipment_assets", [])
        require(isinstance(assets, list), "INVALID_ASSET", f"options[{oidx}].equipment_assets")
        parsed_assets = []
        seen_asset_ids = set()
        for aidx, asset in enumerate(assets):
            require(isinstance(asset, dict), "INVALID_ASSET", f"options[{oidx}].equipment_assets[{aidx}]")
            aid = asset.get("asset_id")
            require(phrase(aid, 40) and aid not in seen_asset_ids, "INVALID_ASSET", f"options[{oidx}].equipment_assets[{aidx}].asset_id")
            seen_asset_ids.add(aid)
            require(phrase(asset.get("name"), 160), "INVALID_ASSET", f"options[{oidx}].equipment_assets[{aidx}].name")
            lifecycle = asset.get("lifecycle_years")
            init_yr = asset.get("initial_purchase_year")
            planned_yr = asset.get("planned_refresh_year")
            require(type(lifecycle) is int and 1 <= lifecycle <= 20, "INVALID_ASSET", f"options[{oidx}].equipment_assets[{aidx}].lifecycle_years")
            require(type(init_yr) is int and 1 <= init_yr <= 5, "INVALID_ASSET", f"options[{oidx}].equipment_assets[{aidx}].initial_purchase_year")
            require(planned_yr is None or (type(planned_yr) is int and planned_yr >= 1), "INVALID_ASSET", f"options[{oidx}].equipment_assets[{aidx}].planned_refresh_year")
            repl_cost = _parse_decimal(asset.get("replacement_cost"), "INVALID_ASSET", f"options[{oidx}].equipment_assets[{aidx}].replacement_cost")
            require(repl_cost >= 0, "INVALID_ASSET", f"options[{oidx}].equipment_assets[{aidx}].replacement_cost")
            asset_curr = _check_currency(asset.get("currency"), f"options[{oidx}].equipment_assets[{aidx}].currency")
            require(type(asset.get("included_in_cost_items")) is bool, "INVALID_ASSET", f"options[{oidx}].equipment_assets[{aidx}].included_in_cost_items")
            parsed_assets.append(
                {
                    "asset_id": aid,
                    "name": asset["name"],
                    "lifecycle_years": lifecycle,
                    "initial_purchase_year": init_yr,
                    "planned_refresh_year": planned_yr,
                    "replacement_cost": repl_cost,
                    "currency": asset_curr,
                    "included_in_cost_items": asset["included_in_cost_items"],
                }
            )

        raw_items = opt.get("cost_items")
        require(isinstance(raw_items, list) and len(raw_items) >= 1, "INVALID_COST_ITEMS", f"options[{oidx}].cost_items")
        seen_item_ids = set()
        parsed_items = []
        for iidx, ci in enumerate(raw_items):
            ipath = f"options[{oidx}].cost_items[{iidx}]"
            require(isinstance(ci, dict), "INVALID_COST_ITEM", ipath)
            cid = ci.get("id")
            require(phrase(cid, 40) and cid not in seen_item_ids, "INVALID_COST_ITEM", f"{ipath}.id")
            seen_item_ids.add(cid)
            cat = ci.get("category")
            require(cat in COST_CATEGORIES, "INVALID_COST_CATEGORY", f"{ipath}.category")
            require(phrase(ci.get("label"), 160), "INVALID_COST_ITEM", f"{ipath}.label")
            driver = ci.get("driver")
            require(driver in DRIVERS, "INVALID_COST_DRIVER", f"{ipath}.driver")
            qty = _parse_decimal(ci.get("quantity"), "INVALID_COST_ITEM", f"{ipath}.quantity")
            require(qty >= 0, "INVALID_COST_ITEM", f"{ipath}.quantity")
            require(phrase(ci.get("unit"), 60), "INVALID_COST_ITEM", f"{ipath}.unit")
            periods = ci.get("periods_per_year")
            require(type(periods) is int and 1 <= periods <= 366, "INVALID_COST_ITEM", f"{ipath}.periods_per_year")
            unit_price = _parse_decimal(ci.get("unit_price"), "INVALID_COST_ITEM", f"{ipath}.unit_price", allow_none=True)
            if unit_price is not None:
                require(unit_price >= 0, "INVALID_COST_ITEM", f"{ipath}.unit_price")
            discount = _parse_decimal(ci.get("discount_rate", "0"), "INVALID_COST_ITEM", f"{ipath}.discount_rate")
            require(Decimal(0) <= discount < Decimal(1), "INVALID_COST_ITEM", f"{ipath}.discount_rate")
            elasticity = _parse_decimal(ci.get("utilization_elasticity", "0"), "INVALID_COST_ITEM", f"{ipath}.utilization_elasticity")
            require(Decimal(0) <= elasticity <= Decimal(1), "INVALID_COST_ITEM", f"{ipath}.utilization_elasticity")
            egress_share = _parse_decimal(ci.get("egress_share", "0"), "INVALID_COST_ITEM", f"{ipath}.egress_share")
            require(Decimal(0) <= egress_share <= Decimal(1), "INVALID_COST_ITEM", f"{ipath}.egress_share")
            if driver in ("egress", "egress_and_growth"):
                require(egress_share > 0, "INVALID_COST_ITEM", f"{ipath}.egress_share")
            years = ci.get("active_years", [1, 2, 3, 4, 5])
            require(
                isinstance(years, list)
                and len(years) >= 1
                and all(type(y) is int and 1 <= y <= 5 for y in years)
                and len(set(years)) == len(years),
                "INVALID_COST_ITEM",
                f"{ipath}.active_years",
            )
            acct = ci.get("accounting_basis", "opex")
            require(acct in ACCOUNTING_BASES, "INVALID_COST_ITEM", f"{ipath}.accounting_basis")
            cov_key = ci.get("coverage_key")
            if cov_key is not None:
                require(phrase(cov_key, 80), "INVALID_COST_ITEM", f"{ipath}.coverage_key")
            asset_id = ci.get("asset_id")
            if asset_id is not None:
                require(phrase(asset_id, 40), "INVALID_COST_ITEM", f"{ipath}.asset_id")
            pmeta = ci.get("pricing")
            require(isinstance(pmeta, dict), "INVALID_PRICING_METADATA", f"{ipath}.pricing")
            require(phrase(pmeta.get("catalog_version"), 80), "INVALID_PRICING_METADATA", f"{ipath}.pricing.catalog_version")
            ret_date = _check_date(pmeta.get("retrieved_date"), "INVALID_DATE", f"{ipath}.pricing.retrieved_date")
            p_curr = _check_currency(pmeta.get("currency"), f"{ipath}.pricing.currency")
            require(phrase(pmeta.get("discount_terms"), 160), "INVALID_PRICING_METADATA", f"{ipath}.pricing.discount_terms")
            p_basis = pmeta.get("price_basis")
            require(p_basis in PRICE_BASES, "INVALID_PRICE_BASIS", f"{ipath}.pricing.price_basis")
            parsed_items.append(
                {
                    "id": cid,
                    "category": cat,
                    "label": ci["label"],
                    "driver": driver,
                    "quantity": qty,
                    "unit": ci["unit"],
                    "periods_per_year": periods,
                    "unit_price": unit_price,
                    "discount_rate": discount,
                    "utilization_elasticity": elasticity,
                    "egress_share": egress_share,
                    "active_years": sorted(years),
                    "accounting_basis": acct,
                    "coverage_key": cov_key,
                    "asset_id": asset_id,
                    "pricing": {
                        "catalog_version": pmeta["catalog_version"],
                        "retrieved_date": ret_date,
                        "currency": p_curr,
                        "discount_terms": pmeta["discount_terms"],
                        "price_basis": p_basis,
                    },
                }
            )

        parsed_options.append(
            {
                "id": oid,
                "name": opt["name"],
                "environment": env,
                "architecture": opt["architecture"],
                "region": opt["region"],
                "constraints": list(constraints),
                "non_comparable_items": [dict(nc) for nc in non_comp],
                "equipment_assets": parsed_assets,
                "cost_items": parsed_items,
            }
        )

    return {
        "fictional": data["fictional"],
        "as_of": as_of,
        "hold_on_rank_reversal": _check_bool(data.get("hold_on_rank_reversal", False), "INVALID_FINOPS_INPUT", "hold_on_rank_reversal"),
        "base_currency": base_currency,
        "tax": tax,
        "horizon_years": 5,
        "growth_rate": growth_rate,
        "baseline_egress_tb": egress_tb,
        "baseline_util": util_rate,
        "baseline": baseline,
        "fx_map": fx_map,
        "budget": {
            "annual_budget_limit": annual_limit,
            "five_year_budget_limit": five_year_limit,
            "warning_threshold_pct": warn_pct,
            "anomaly_spike_pct": spike_pct,
            "detection_cadence": budget["detection_cadence"],
            "escalation_owner": budget["escalation_owner"],
        },
        "allocations": parsed_allocs,
        "optimization_owners": [dict(row) for row in levers],
        "sensitivity_scenarios": parsed_sens,
        "options": parsed_options,
    }


def _evaluate_item_year_decimal(item, year, *, growth_rate, egress_tb, util_rate, fx_rate):
    if year not in item["active_years"]:
        return Decimal(0)
    if item["unit_price"] is None or fx_rate is None:
        return None
    driver = item["driver"]
    growth_mult = (Decimal(1) + growth_rate) ** (year - 1) if "growth" in driver else Decimal(1)
    if driver in ("egress", "egress_and_growth"):
        base_units = egress_tb * item["egress_share"] * Decimal(item["periods_per_year"])
    else:
        util_mult = (
            (Decimal(1) - item["utilization_elasticity"]) + item["utilization_elasticity"] * util_rate
            if "utilization" in driver
            else Decimal(1)
        )
        base_units = item["quantity"] * Decimal(item["periods_per_year"]) * util_mult
    net_factor = Decimal(1) - item["discount_rate"]
    local_amount = base_units * growth_mult * item["unit_price"] * net_factor
    return local_amount * fx_rate


def _evaluate_item_year_fraction(item, year, *, growth_rate, egress_tb, util_rate, fx_rate):
    """Independent Fraction calculation path for cross-verification."""
    if year not in item["active_years"]:
        return Fraction(0)
    if item["unit_price"] is None or fx_rate is None:
        return None
    driver = item["driver"]
    g = Fraction(growth_rate)
    growth_mult = (Fraction(1) + g) ** (year - 1) if "growth" in driver else Fraction(1)
    if driver in ("egress", "egress_and_growth"):
        base_units = Fraction(egress_tb) * Fraction(item["egress_share"]) * Fraction(item["periods_per_year"])
    else:
        e = Fraction(item["utilization_elasticity"])
        u = Fraction(util_rate)
        util_mult = (Fraction(1) - e) + e * u if "utilization" in driver else Fraction(1)
        base_units = Fraction(item["quantity"]) * Fraction(item["periods_per_year"]) * util_mult
    net_factor = Fraction(1) - Fraction(item["discount_rate"])
    return base_units * growth_mult * Fraction(item["unit_price"]) * net_factor * Fraction(fx_rate)


def _fx_lookup(fx_map, currency, base_currency, fx_multiplier=Decimal(1)):
    if currency == base_currency:
        return Decimal(1), True, None
    entry = fx_map.get(currency)
    if entry is None:
        return None, False, f"Missing exchange rate for {currency}->{base_currency}"
    if entry["rate"] is None:
        return None, False, f"Unverified exchange rate for {currency}->{base_currency}"
    if not entry["complete"]:
        return entry["rate"] * fx_multiplier, False, f"Incomplete FX metadata (as_of/source) for {currency}"
    return entry["rate"] * fx_multiplier, True, None


def _evaluate_option(opt, ctx, *, egress_tb, util_rate, fx_multiplier=Decimal(1)):
    base_currency = ctx["base_currency"]
    fx_map = ctx["fx_map"]
    growth_rate = ctx["growth_rate"]

    annual_totals = {y: Decimal(0) for y in range(1, 6)}
    category_totals = {cat: Decimal(0) for cat in COST_CATEGORIES}
    category_by_year = {cat: {y: Decimal(0) for y in range(1, 6)} for cat in COST_CATEGORIES}
    item_rows = []
    missing_fx = []
    incomplete_fx = []
    unverified_items = []
    price_bases = set()

    # Double-counting checks
    double_counts = []
    coverage_seen = {}
    asset_accounting = {}

    for ci in opt["cost_items"]:
        price_bases.add(ci["pricing"]["price_basis"])
        cov = ci["coverage_key"]
        if cov:
            for y in ci["active_years"]:
                prev = coverage_seen.get((cov, y))
                if prev is not None:
                    double_counts.append(
                        f"{opt['id']}: duplicate coverage '{cov}' in Y{y} ({prev} and {ci['id']})"
                    )
                else:
                    coverage_seen[(cov, y)] = ci["id"]
        if ci["asset_id"]:
            asset_accounting.setdefault(ci["asset_id"], set()).add(ci["accounting_basis"])

        fx_rate, fx_ok, fx_issue = _fx_lookup(fx_map, ci["pricing"]["currency"], base_currency, fx_multiplier)
        if fx_rate is None:
            missing_fx.append(f"{opt['id']}/{ci['id']}: {fx_issue}")
        elif not fx_ok:
            incomplete_fx.append(f"{opt['id']}/{ci['id']}: {fx_issue}")
        if ci["unit_price"] is None:
            unverified_items.append(f"{opt['id']}/{ci['id']}: unit_price is unverified")

        yearly_vals = {}
        item_complete = True
        item_total = Decimal(0)
        for y in range(1, 6):
            val = _evaluate_item_year_decimal(
                ci,
                y,
                growth_rate=growth_rate,
                egress_tb=egress_tb,
                util_rate=util_rate,
                fx_rate=fx_rate,
            )
            yearly_vals[y] = val
            if val is None:
                item_complete = False
            else:
                item_total += val
        item_rows.append(
            {
                "id": ci["id"],
                "category": ci["category"],
                "label": ci["label"],
                "driver": ci["driver"],
                "accounting_basis": ci["accounting_basis"],
                "asset_id": ci["asset_id"],
                "pricing": ci["pricing"],
                "yearly": yearly_vals,
                "five_year_total": item_total if item_complete else None,
            }
        )
        if item_complete:
            for y in range(1, 6):
                annual_totals[y] += yearly_vals[y]
                category_by_year[ci["category"]][y] += yearly_vals[y]
            category_totals[ci["category"]] += item_total

    for aid, bases in sorted(asset_accounting.items()):
        if "capex" in bases and ("depreciation" in bases or "lease" in bases):
            double_counts.append(
                f"{opt['id']}: asset '{aid}' counted under both capex and {sorted(bases - {'capex'})}"
            )

    complete_cost = not missing_fx and not unverified_items
    five_year_tco = sum(annual_totals.values(), Decimal(0)) if complete_cost else None

    # Equipment refresh deferral check
    refresh_issues = []
    unbooked_refresh_cost = Decimal(0)
    unbooked_refresh_known = True
    for asset in opt["equipment_assets"]:
        expected_yr = asset["initial_purchase_year"] + asset["lifecycle_years"]
        planned_yr = asset["planned_refresh_year"]
        fx_rate, fx_ok, fx_issue = _fx_lookup(fx_map, asset["currency"], base_currency, fx_multiplier)
        if fx_rate is None:
            missing_fx.append(f"{opt['id']}/{asset['asset_id']}: {fx_issue}")
            unbooked_refresh_known = False
            repl_base = None
        else:
            if not fx_ok:
                incomplete_fx.append(f"{opt['id']}/{asset['asset_id']}: {fx_issue}")
            repl_base = asset["replacement_cost"] * fx_rate

        if expected_yr <= 5:
            # A delayed replacement can retain payments from its original
            # schedule. Never credit the initial purchase or operating costs.
            last_year = min(planned_yr or 5, 5)
            payments = [
                row["yearly"][year]
                for row in item_rows
                if row["asset_id"] == asset["asset_id"] and row["accounting_basis"] == "capex"
                for year in range(min(expected_yr, last_year), last_year + 1)
                if year > asset["initial_purchase_year"]
            ]
            shortfall = (
                max(Decimal(0), repl_base - sum(payments, Decimal(0)))
                if repl_base is not None and None not in payments else None
            )
            if shortfall is None:
                unbooked_refresh_known = False
            else:
                unbooked_refresh_cost += shortfall
            if planned_yr is None or planned_yr > 5:
                refresh_issues.append(
                    {
                        "code": "EQUIPMENT_REFRESH_DEFERRED",
                        "asset_id": asset["asset_id"],
                        "expected_refresh_year": expected_yr,
                        "planned_refresh_year": planned_yr,
                        "unbooked_refresh_cost": _exact_str(shortfall),
                        "reason": (
                            f"{opt['id']}/{asset['asset_id']}: expected Y{expected_yr} refresh deferred "
                            f"outside 5-year horizon (planned: {planned_yr or 'none'})"
                        ),
                    }
                )
            else:
                if planned_yr > expected_yr:
                    refresh_issues.append(
                        {
                            "code": "EQUIPMENT_REFRESH_DEFERRED",
                            "asset_id": asset["asset_id"],
                            "expected_refresh_year": expected_yr,
                            "planned_refresh_year": planned_yr,
                            "unbooked_refresh_cost": "0",
                            "reason": (
                                f"{opt['id']}/{asset['asset_id']}: refresh delayed from Y{expected_yr} to Y{planned_yr} "
                                f"beyond {asset['lifecycle_years']}-year lifecycle"
                            ),
                        }
                    )
                if not asset["included_in_cost_items"] or shortfall is None or shortfall > 0:
                    refresh_issues.append(
                        {
                            "code": "UNBOOKED_REFRESH_COST",
                            "asset_id": asset["asset_id"],
                            "expected_refresh_year": expected_yr,
                            "planned_refresh_year": planned_yr,
                            "unbooked_refresh_cost": _exact_str(shortfall),
                            "reason": (
                                f"{opt['id']}/{asset['asset_id']}: Y{planned_yr} refresh cost not fully booked in cost_items"
                            ),
                        }
                    )

    if missing_fx:
        complete_cost = False
        five_year_tco = None

    adjusted_tco = (
        five_year_tco + unbooked_refresh_cost
        if five_year_tco is not None and unbooked_refresh_known
        else None
    )
    material_non_comparable = [nc for nc in opt["non_comparable_items"] if nc["material"]]

    basis_label = (
        next(iter(price_bases)) if len(price_bases) == 1 else "mixed"
    )

    # Budget breach and anomaly checks
    budget = ctx["budget"]
    budget_alerts = []
    if complete_cost:
        warn_annual = budget["annual_budget_limit"] * budget["warning_threshold_pct"]
        for y in range(1, 6):
            yr_cost = annual_totals[y]
            if yr_cost > budget["annual_budget_limit"]:
                budget_alerts.append(
                    {
                        "scope": f"Y{y}",
                        "severity": "breach",
                        "actual": _exact_str(yr_cost),
                        "limit": _exact_str(budget["annual_budget_limit"]),
                        "message": f"{opt['id']} Y{y} cost exceeds annual budget limit",
                    }
                )
            elif yr_cost >= warn_annual:
                budget_alerts.append(
                    {
                        "scope": f"Y{y}",
                        "severity": "warning",
                        "actual": _exact_str(yr_cost),
                        "limit": _exact_str(budget["annual_budget_limit"]),
                        "message": f"{opt['id']} Y{y} cost reaches warning threshold",
                    }
                )
            if y > 1 and annual_totals[y - 1] > 0:
                yoy = (yr_cost - annual_totals[y - 1]) / annual_totals[y - 1]
                if yoy > budget["anomaly_spike_pct"]:
                    budget_alerts.append(
                        {
                            "scope": f"Y{y}_vs_Y{y - 1}",
                            "severity": "anomaly",
                            "actual": _exact_str(yr_cost),
                            "limit": _exact_str(annual_totals[y - 1]),
                            "message": f"{opt['id']} Y{y} increases by more than anomaly spike threshold over Y{y - 1}",
                        }
                    )
        if five_year_tco > budget["five_year_budget_limit"]:
            budget_alerts.append(
                {
                    "scope": "5Y_TCO",
                    "severity": "breach",
                    "actual": _exact_str(five_year_tco),
                    "limit": _exact_str(budget["five_year_budget_limit"]),
                    "message": f"{opt['id']} 5-year TCO exceeds 5-year budget limit",
                }
            )

    return {
        "id": opt["id"],
        "name": opt["name"],
        "environment": opt["environment"],
        "architecture": opt["architecture"],
        "region": opt["region"],
        "constraints": opt["constraints"],
        "non_comparable_items": opt["non_comparable_items"],
        "material_non_comparable": material_non_comparable,
        "price_basis": basis_label,
        "complete_cost": complete_cost,
        "annual_totals": annual_totals if complete_cost else {y: None for y in range(1, 6)},
        "category_totals": category_totals if complete_cost else {c: None for c in COST_CATEGORIES},
        "category_by_year": category_by_year,
        "five_year_tco": five_year_tco,
        "unbooked_refresh_cost": unbooked_refresh_cost if unbooked_refresh_known else None,
        "refresh_adjusted_5yr_tco": adjusted_tco,
        "item_rows": item_rows,
        "missing_fx": missing_fx,
        "incomplete_fx": incomplete_fx,
        "unverified_items": unverified_items,
        "double_counts": double_counts,
        "refresh_issues": refresh_issues,
        "budget_alerts": budget_alerts,
    }


def _independent_reconcile(ctx, evaluated_options):
    """Independently recompute 5-year TCO via Fraction sums by category and by year."""
    rows = []
    discrepancies = []
    for opt_spec, ev in zip(ctx["options"], evaluated_options):
        if not ev["complete_cost"]:
            rows.append(
                {
                    "option_id": ev["id"],
                    "primary_5yr_tco": None,
                    "independent_5yr_tco": None,
                    "variance": None,
                    "matched": None,
                    "note": "Skipped due to incomplete cost or missing FX rate",
                }
            )
            continue
        # Independent sum: accumulate by category across years using Fraction.
        cat_sum = Fraction(0)
        for cat in COST_CATEGORIES:
            for ci in opt_spec["cost_items"]:
                if ci["category"] != cat:
                    continue
                fx_rate, _, _ = _fx_lookup(ctx["fx_map"], ci["pricing"]["currency"], ctx["base_currency"])
                for y in range(1, 6):
                    cat_sum += _evaluate_item_year_fraction(
                        ci,
                        y,
                        growth_rate=ctx["growth_rate"],
                        egress_tb=ctx["baseline_egress_tb"],
                        util_rate=ctx["baseline_util"],
                        fx_rate=fx_rate,
                    )
        # Cross-check against sum of annual totals and sum of category totals.
        primary_frac = Fraction(ev["five_year_tco"])
        annual_sum_frac = sum(Fraction(ev["annual_totals"][y]) for y in range(1, 6))
        category_sum_frac = sum(Fraction(ev["category_totals"][c]) for c in COST_CATEGORIES)
        delta = primary_frac - cat_sum
        matched = delta == 0 and primary_frac == annual_sum_frac == category_sum_frac
        if not matched:
            discrepancies.append(f"{ev['id']}: primary vs independent delta {delta}")
        if delta != 0:
            indep_str = str(cat_sum)
            var_str = str(delta)
        else:
            indep_str = _exact_str(ev["five_year_tco"])
            var_str = "0"
        rows.append(
            {
                "option_id": ev["id"],
                "primary_5yr_tco": _exact_str(ev["five_year_tco"]),
                "independent_5yr_tco": indep_str,
                "variance": var_str,
                "matched": matched,
                "note": "Exact match (Fraction by-category and annual cross-check)" if matched else "Mismatch detected",
            }
        )
    return {
        "matched": len(discrepancies) == 0,
        "checked_options": sum(1 for r in rows if r["matched"] is not None),
        "discrepancies": discrepancies,
        "rows": rows,
    }


def _rank_options(evaluated_options):
    comparable = [ev for ev in evaluated_options if ev["five_year_tco"] is not None]
    if not comparable:
        return [], [], False
    ordered = sorted(comparable, key=lambda ev: (ev["five_year_tco"], ev["id"]))
    min_tco = ordered[0]["five_year_tco"]
    lowest = [ev["id"] for ev in ordered if ev["five_year_tco"] == min_tco]
    is_tie = len(lowest) > 1
    return ordered, lowest, is_tie


def _allocate_departments(ctx, target_option):
    rows = []
    if target_option is None or target_option["five_year_tco"] is None:
        return rows
    for alloc in ctx["allocations"]:
        yearly = {
            f"Y{y}": target_option["annual_totals"][y] * alloc["share"]
            for y in range(1, 6)
        }
        total = target_option["five_year_tco"] * alloc["share"]
        rows.append(
            {
                "option_id": target_option["id"],
                "department": alloc["department"],
                "cost_center": alloc["cost_center"],
                "share": _exact_str(alloc["share"]),
                "allocation_basis": alloc["allocation_basis"],
                "owner": alloc["owner"],
                "yearly": {k: _exact_str(v) for k, v in yearly.items()},
                "five_year_allocated": _exact_str(total),
                "_yearly_dec": yearly,
                "_total_dec": total,
            }
        )
    return rows


def analyze(data):
    """Evaluate 5-year multi-cloud & on-premises TCO and FinOps controls."""
    ctx = _validate_and_parse(data)
    places = _money_places(ctx["base_currency"])

    evaluated = [
        _evaluate_option(
            opt,
            ctx,
            egress_tb=ctx["baseline_egress_tb"],
            util_rate=ctx["baseline_util"],
        )
        for opt in ctx["options"]
    ]
    reconciliation = _independent_reconcile(ctx, evaluated)

    findings = []
    blocking_reasons = []

    present_envs = {ev["environment"] for ev in evaluated}
    missing_core = [e for e in CORE_ENVIRONMENTS if e not in present_envs]
    if missing_core:
        findings.append(f"MISSING_CORE_ENVIRONMENTS: missing {', '.join(missing_core)}")

    # Price basis distinction & cross-option comparability
    option_bases = {ev["price_basis"] for ev in evaluated}
    if "mixed" in option_bases or len(option_bases) > 1:
        msg = "MIXED_PRICE_BASIS: cannot rank fictional unit prices against actual vendor quotes"
        findings.append(msg)
        blocking_reasons.append(msg)

    for ev in evaluated:
        for msg in ev["missing_fx"]:
            entry = f"MISSING_FX_RATE: {msg}"
            findings.append(entry)
            blocking_reasons.append(entry)
        for msg in ev["incomplete_fx"]:
            entry = f"INCOMPLETE_FX_METADATA: {msg}"
            findings.append(entry)
            blocking_reasons.append(entry)
        for msg in ev["unverified_items"]:
            entry = f"UNVERIFIED_UNIT_PRICE: {msg}"
            findings.append(entry)
            blocking_reasons.append(entry)
        for msg in ev["double_counts"]:
            entry = f"DOUBLE_COUNTING_DETECTED: {msg}"
            findings.append(entry)
            blocking_reasons.append(entry)
        for ri in ev["refresh_issues"]:
            entry = f"{ri['code']}: {ri['reason']}"
            findings.append(entry)
            blocking_reasons.append(entry)
        for nc in ev["material_non_comparable"]:
            entry = f"MATERIAL_NON_COMPARABLE_ITEM: {ev['id']} - {nc['item']} ({nc['reason']})"
            findings.append(entry)
            blocking_reasons.append(entry)

    if not reconciliation["matched"]:
        for d in reconciliation["discrepancies"]:
            entry = f"RECONCILIATION_MISMATCH: {d}"
            findings.append(entry)
            blocking_reasons.append(entry)

    integrity_blocked = bool(blocking_reasons)

    ordered, lowest_ids, is_tie = _rank_options(evaluated)
    if is_tie:
        msg = f"UNCERTAIN_LOWEST_COST: exact 5-year TCO tie between {', '.join(lowest_ids)}"
        findings.append(msg)
        blocking_reasons.append(msg)
    elif len(ordered) < len(evaluated):
        msg = "UNCERTAIN_LOWEST_COST: one or more options lack complete 5-year TCO"
        findings.append(msg)
        blocking_reasons.append(msg)

    # Sensitivity analysis (egress, utilization, optional FX stress)
    baseline_winner = (
        lowest_ids[0]
        if (not integrity_blocked and len(lowest_ids) == 1 and len(ordered) == len(evaluated))
        else None
    )
    sensitivity_results = []
    for sc in ctx["sensitivity_scenarios"]:
        sc_evals = [
            _evaluate_option(
                opt,
                ctx,
                egress_tb=sc["egress_tb"],
                util_rate=sc["utilization_rate"],
                fx_multiplier=sc["fx_multiplier"],
            )
            for opt in ctx["options"]
        ]
        sc_ordered, sc_lowest, sc_tie = _rank_options(sc_evals)
        sc_integrity_blocked = integrity_blocked or any(
            ev["missing_fx"]
            or ev["incomplete_fx"]
            or ev["unverified_items"]
            or ev["double_counts"]
            or ev["refresh_issues"]
            or ev["material_non_comparable"]
            for ev in sc_evals
        )
        sc_comparable = not sc_integrity_blocked and len(sc_ordered) == len(sc_evals)
        sc_winner = sc_lowest[0] if (sc_comparable and len(sc_lowest) == 1) else None
        rank_changed = (
            sc_winner != baseline_winner
            if baseline_winner is not None and sc_winner is not None else None
        )
        if rank_changed:
            msg = (
                f"SENSITIVITY_RANK_CHANGE: {sc['id']} shifts lowest-cost option "
                f"from {baseline_winner} to {sc_winner}"
            )
            findings.append(msg)
            if ctx["hold_on_rank_reversal"]:
                blocking_reasons.append(msg)
        sensitivity_results.append(
            {
                "id": sc["id"],
                "name": sc["name"],
                "parameters": {
                    "egress_tb": _exact_str(sc["egress_tb"]),
                    "utilization_rate": _exact_str(sc["utilization_rate"]),
                    "fx_multiplier": _exact_str(sc["fx_multiplier"]),
                },
                "option_tcos": {
                    ev["id"]: _exact_str(ev["five_year_tco"]) for ev in sc_evals
                },
                "lowest_options": sc_lowest if sc_comparable else [],
                "tie": sc_tie if sc_comparable else False,
                "rank_changed": rank_changed,
                "lowest_5yr_tco": (
                    _exact_str(sc_ordered[0]["five_year_tco"])
                    if (sc_comparable and sc_ordered)
                    else None
                ),
            }
        )

    # Budget breach findings (informational/governance unless blocked by integrity issue)
    for ev in evaluated:
        for alert in ev["budget_alerts"]:
            if alert["severity"] == "breach":
                findings.append(f"BUDGET_BREACH: {alert['message']} ({alert['actual']} > {alert['limit']})")

    status = "held" if blocking_reasons else "ok"
    recommended_option = lowest_ids[0] if status == "ok" and len(lowest_ids) == 1 else None
    all_fictional = option_bases == {"fictional"}
    contains_fictional = "fictional" in option_bases or "mixed" in option_bases

    # Department allocation for recommended option (or lowest comparable reference option when held)
    alloc_target = (
        next((ev for ev in evaluated if ev["id"] == recommended_option), None)
        if recommended_option
        else (ordered[0] if ordered else None)
    )
    dept_allocations = _allocate_departments(ctx, alloc_target)
    dept_alloc_reconciled = True
    if alloc_target is not None and alloc_target["five_year_tco"] is not None:
        alloc_sum = sum((r["_total_dec"] for r in dept_allocations), Decimal(0))
        dept_alloc_reconciled = alloc_sum == alloc_target["five_year_tco"]
        if not dept_alloc_reconciled:
            msg = f"RECONCILIATION_MISMATCH: department allocation sum differs from {alloc_target['id']} 5-year TCO"
            findings.append(msg)
            blocking_reasons.append(msg)
            status = "held"
            recommended_option = None

    if status == "ok":
        winner = next(ev for ev in evaluated if ev["id"] == recommended_option)
        basis_note = "fictional unit prices (not procurement quotes)" if all_fictional else "actual unit prices"
        summary = (
            f"Lowest 5-year TCO is {winner['name']} ({winner['id']}) at "
            f"{_fmt_decimal(winner['five_year_tco'], places)} {ctx['base_currency']} "
            f"({ctx['tax']} tax) using {basis_note}; independent reconciliation matched."
        )
    else:
        summary = (
            f"Comparison held ({len(blocking_reasons)} blocking issue(s)); "
            "lowest-cost selection suspended until pricing, FX, double-counting, or refresh issues are resolved."
        )

    # Build editable tables (all Excel sheet names <= 31 chars, no forbidden characters).
    option_rows = []
    for ev in evaluated:
        budget_status = "Unverified"
        if ev["five_year_tco"] is not None:
            budget_status = (
                "Over 5Y budget"
                if ev["five_year_tco"] > ctx["budget"]["five_year_budget_limit"]
                else "Within 5Y budget"
            )
        nc_text = "; ".join(
            f"{nc['item']} ({'material' if nc['material'] else 'note'})"
            for nc in ev["non_comparable_items"]
        ) or "None"
        option_rows.append(
            [
                ev["id"],
                ev["name"],
                ev["environment"],
                ev["region"],
                ev["price_basis"],
                _table_number(ev["five_year_tco"], places),
                _table_number(ev["refresh_adjusted_5yr_tco"], places),
                budget_status,
                "; ".join(ev["constraints"]) or "None",
                nc_text,
            ]
        )

    annual_rows = []
    for ev in evaluated:
        for row in ev["item_rows"]:
            pm = row["pricing"]
            annual_rows.append(
                [
                    ev["id"],
                    row["id"],
                    row["category"],
                    row["label"],
                    _table_number(row["yearly"][1], places),
                    _table_number(row["yearly"][2], places),
                    _table_number(row["yearly"][3], places),
                    _table_number(row["yearly"][4], places),
                    _table_number(row["yearly"][5], places),
                    _table_number(row["five_year_total"], places),
                    pm["catalog_version"],
                    pm["retrieved_date"],
                    pm["currency"],
                    pm["discount_terms"],
                    pm["price_basis"],
                ]
            )

    category_rows = []
    for ev in evaluated:
        category_rows.append(
            [
                ev["id"],
                ev["environment"],
                *(_table_number(ev["category_totals"][cat], places) for cat in COST_CATEGORIES),
                _table_number(ev["five_year_tco"], places),
            ]
        )

    alloc_rows = [
        [
            r["option_id"],
            r["department"],
            r["cost_center"],
            _table_number(Decimal(r["share"]) * Decimal(100), 2),
            r["allocation_basis"],
            r["owner"],
            *(_table_number(r["_yearly_dec"][f"Y{y}"], places) for y in range(1, 6)),
            _table_number(r["_total_dec"], places),
        ]
        for r in dept_allocations
    ]

    finops_control_rows = [
        [
            "BUDGET-ANNUAL",
            "Budget guardrail",
            f"Annual limit <= {_fmt_decimal(ctx['budget']['annual_budget_limit'], places)} {ctx['base_currency']}",
            f"Warn >= {_fmt_decimal(ctx['budget']['warning_threshold_pct'] * Decimal(100), 0)}%, spike > {_fmt_decimal(ctx['budget']['anomaly_spike_pct'] * Decimal(100), 0)}% YoY",
            ctx["budget"]["escalation_owner"],
            ctx["budget"]["detection_cadence"],
            "Escalate to FinOps Lead & freeze non-essential spend",
        ],
        [
            "BUDGET-5Y",
            "Budget guardrail",
            f"5Y TCO <= {_fmt_decimal(ctx['budget']['five_year_budget_limit'], places)} {ctx['base_currency']}",
            "Any option or revised forecast exceeding 5-year ceiling",
            ctx["budget"]["escalation_owner"],
            ctx["budget"]["detection_cadence"],
            "Require executive re-approval before commitment",
        ],
    ]
    for lever in ctx["optimization_owners"]:
        finops_control_rows.append(
            [
                lever["lever_id"],
                lever["area"],
                lever["target_metric"],
                lever["trigger_condition"],
                lever["owner"],
                lever["review_cadence"],
                lever["action"],
            ]
        )

    sensitivity_rows = [
        [
            "BASELINE",
            "Baseline workload",
            _exact_str(ctx["baseline_egress_tb"]),
            _exact_str(ctx["baseline_util"]),
            "1",
            recommended_option or "HELD",
            _table_number(ordered[0]["five_year_tco"], places) if (status == "ok" and ordered) else "Unverified",
            "No" if baseline_winner is not None else "Unverified",
        ]
    ]
    for sc in sensitivity_results:
        winner_label = (
            ", ".join(sc["lowest_options"]) if sc["lowest_options"] else "HELD"
        )
        sensitivity_rows.append(
            [
                sc["id"],
                sc["name"],
                sc["parameters"]["egress_tb"],
                sc["parameters"]["utilization_rate"],
                sc["parameters"]["fx_multiplier"],
                winner_label,
                _table_number(Decimal(sc["lowest_5yr_tco"]), places) if sc["lowest_5yr_tco"] is not None else "Unverified",
                ("Yes" if sc["rank_changed"] else "No") if sc["rank_changed"] is not None else "Unverified",
            ]
        )

    recon_rows = [
        [
            r["option_id"],
            _table_number(Decimal(r["primary_5yr_tco"]), places) if r["primary_5yr_tco"] is not None else "Unverified",
            _table_number(Decimal(r["independent_5yr_tco"]), places) if (r["independent_5yr_tco"] is not None and "/" not in r["independent_5yr_tco"]) else (r["independent_5yr_tco"] or "Unverified"),
            r["variance"] if r["variance"] is not None else "Unverified",
            "Yes" if r["matched"] is True else ("No" if r["matched"] is False else "Skipped"),
            r["note"],
        ]
        for r in reconciliation["rows"]
    ]

    tables = [
        {
            "name": "Option Comparison",
            "headers": [
                "Option ID",
                "Option Name",
                "Environment",
                "Region",
                "Price Basis",
                f"5Y TCO ({ctx['base_currency']})",
                f"Refresh-Adjusted 5Y ({ctx['base_currency']})",
                "Budget Status",
                "Constraints",
                "Non-Comparable Items",
            ],
            "rows": option_rows,
        },
        {
            "name": "Annual Costs",
            "headers": [
                "Option ID",
                "Item ID",
                "Category",
                "Cost Item",
                "Y1",
                "Y2",
                "Y3",
                "Y4",
                "Y5",
                "5Y Total",
                "Catalog Version",
                "Retrieved Date",
                "Currency",
                "Discount Terms",
                "Price Basis",
            ],
            "rows": annual_rows,
        },
        {
            "name": "Category Breakdown",
            "headers": [
                "Option ID",
                "Environment",
                "Compute",
                "Storage",
                "Network",
                "Backup",
                "License",
                "Migration/Parallel",
                "Facility/Maint/Ops",
                "5Y TCO",
            ],
            "rows": category_rows,
        },
        {
            "name": "Department Allocation",
            "headers": [
                "Reference Option",
                "Department",
                "Cost Center",
                "Share (%)",
                "Allocation Basis",
                "Owner",
                "Y1",
                "Y2",
                "Y3",
                "Y4",
                "Y5",
                "5Y Allocated",
            ],
            "rows": alloc_rows,
        },
        {
            "name": "FinOps Controls",
            "headers": [
                "Control ID",
                "Area",
                "Target / Threshold",
                "Breach / Trigger Condition",
                "Owner",
                "Cadence",
                "Action",
            ],
            "rows": finops_control_rows,
        },
        {
            "name": "Sensitivity Checks",
            "headers": [
                "Scenario ID",
                "Scenario",
                "Monthly Egress (TB)",
                "Utilization Rate",
                "FX Multiplier",
                "Lowest Option",
                f"Lowest 5Y TCO ({ctx['base_currency']})",
                "Rank Changed",
            ],
            "rows": sensitivity_rows,
        },
        {
            "name": "Reconciliation",
            "headers": [
                "Option ID",
                "Primary 5Y TCO",
                "Independent 5Y TCO",
                "Variance",
                "Matched",
                "Verification Note",
            ],
            "rows": recon_rows,
        },
    ]

    # Machine-readable evidence (all JSON-safe, exact canonical decimal strings).
    options_evidence = {}
    for ev in evaluated:
        options_evidence[ev["id"]] = {
            "name": ev["name"],
            "environment": ev["environment"],
            "architecture": ev["architecture"],
            "region": ev["region"],
            "price_basis": ev["price_basis"],
            "complete_cost": ev["complete_cost"],
            "annual_totals": {
                f"Y{y}": _exact_str(ev["annual_totals"][y]) for y in range(1, 6)
            },
            "category_totals": {
                cat: _exact_str(ev["category_totals"][cat]) for cat in COST_CATEGORIES
            },
            "five_year_tco": _exact_str(ev["five_year_tco"]),
            "within_five_year_budget": (
                ev["five_year_tco"] <= ctx["budget"]["five_year_budget_limit"]
                if ev["five_year_tco"] is not None
                else None
            ),
            "unbooked_refresh_cost": _exact_str(ev["unbooked_refresh_cost"]),
            "refresh_adjusted_5yr_tco": _exact_str(ev["refresh_adjusted_5yr_tco"]),
            "constraints": ev["constraints"],
            "non_comparable_items": ev["non_comparable_items"],
            "double_counting_issues": ev["double_counts"],
            "refresh_issues": ev["refresh_issues"],
            "missing_fx": ev["missing_fx"],
            "incomplete_fx": ev["incomplete_fx"],
            "budget_alerts": ev["budget_alerts"],
        }

    return {
        "status": status,
        "summary": summary,
        "tables": tables,
        "findings": findings,
        "fictional": ctx["fictional"],
        "as_of": ctx["as_of"],
        "base_currency": ctx["base_currency"],
        "tax": ctx["tax"],
        "horizon_years": ctx["horizon_years"],
        "price_basis_summary": {
            "bases_present": sorted(option_bases),
            "contains_fictional_prices": contains_fictional,
            "procurement_quote_verified": not contains_fictional and status == "ok",
        },
        "recommended_option": recommended_option,
        "ranking": [
            {"option_id": ev["id"], "five_year_tco": _exact_str(ev["five_year_tco"])}
            for ev in ordered
        ],
        "blocking_reasons": blocking_reasons,
        "options": options_evidence,
        "department_allocations": [
            {k: v for k, v in r.items() if not k.startswith("_")}
            for r in dept_allocations
        ],
        "department_allocation_reconciled": dept_alloc_reconciled,
        "sensitivity": sensitivity_results,
        "reconciliation": reconciliation,
    }
