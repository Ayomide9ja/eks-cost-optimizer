# eks-cost-optimizer — by Ayomide Olaniran Timothy (@Ayomide9ja)
"""Editable price estimates.

These are deliberately *estimates*, not a live price feed: on-demand Linux
hourly rates in the region of us-east-1 at the time of writing, rounded.
Real bills vary by region, Savings Plans / Reserved Instances, Spot market
and negotiated discounts, so every report states that savings are
directional. Override any value with ``--pricing overrides.json`` using the
same keys; unknown instance types fall back to ``default_instance_hourly``
and are flagged in the report so the gap is visible, never silent.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

HOURS_PER_MONTH = 730

# On-demand hourly USD estimates for instance types commonly used as EKS
# managed node groups. Graviton (g) variants are roughly 20% cheaper than
# their x86 counterparts, which the Graviton rule relies on.
INSTANCE_HOURLY_USD: dict[str, float] = {
    "t3.medium": 0.0416, "t3.large": 0.0832, "t3.xlarge": 0.1664,
    "t3a.large": 0.0752, "t3a.xlarge": 0.1504,
    "t4g.medium": 0.0336, "t4g.large": 0.0672, "t4g.xlarge": 0.1344,
    "m5.large": 0.096, "m5.xlarge": 0.192, "m5.2xlarge": 0.384,
    "m5.4xlarge": 0.768,
    "m6i.large": 0.096, "m6i.xlarge": 0.192, "m6i.2xlarge": 0.384,
    "m6g.large": 0.077, "m6g.xlarge": 0.154, "m6g.2xlarge": 0.308,
    "m7g.large": 0.0816, "m7g.xlarge": 0.1632, "m7g.2xlarge": 0.3264,
    "c5.large": 0.085, "c5.xlarge": 0.17, "c5.2xlarge": 0.34,
    "c6i.xlarge": 0.17, "c6i.2xlarge": 0.34,
    "c6g.xlarge": 0.136, "c6g.2xlarge": 0.272,
    "c7g.xlarge": 0.1445, "c7g.2xlarge": 0.289,
    "r5.large": 0.126, "r5.xlarge": 0.252, "r5.2xlarge": 0.504,
    "r6g.large": 0.1008, "r6g.xlarge": 0.2016, "r6g.2xlarge": 0.4032,
    "r7g.xlarge": 0.2142, "r7g.2xlarge": 0.4284,
}

# x86 -> Graviton equivalent used by the migration-opportunity rule.
GRAVITON_EQUIVALENT: dict[str, str] = {
    "m5.large": "m6g.large", "m5.xlarge": "m6g.xlarge",
    "m5.2xlarge": "m6g.2xlarge",
    "m6i.large": "m7g.large", "m6i.xlarge": "m7g.xlarge",
    "m6i.2xlarge": "m7g.2xlarge",
    "c5.xlarge": "c6g.xlarge", "c5.2xlarge": "c6g.2xlarge",
    "c6i.xlarge": "c7g.xlarge", "c6i.2xlarge": "c7g.2xlarge",
    "r5.large": "r6g.large", "r5.xlarge": "r6g.xlarge",
    "r5.2xlarge": "r6g.2xlarge",
    "t3.medium": "t4g.medium", "t3.large": "t4g.large",
    "t3.xlarge": "t4g.xlarge",
}

# EBS $/GiB-month estimates.
EBS_GIB_MONTH_USD: dict[str, float] = {
    "gp2": 0.10, "gp3": 0.08, "io1": 0.125, "io2": 0.125,
    "st1": 0.045, "sc1": 0.015, "standard": 0.05,
}


@dataclass
class Pricing:
    instance_hourly: dict[str, float] = field(
        default_factory=lambda: dict(INSTANCE_HOURLY_USD))
    ebs_gib_month: dict[str, float] = field(
        default_factory=lambda: dict(EBS_GIB_MONTH_USD))
    eks_control_plane_hourly: float = 0.10
    # Extended support bills the control plane at a higher hourly rate;
    # the premium is what an upgrade avoids. Verify against current AWS
    # documentation before acting — support windows move every release.
    eks_extended_support_hourly: float = 0.60
    # Oldest Kubernetes minor version assumed to still be in standard
    # support. Configurable for the same reason as above.
    min_standard_version: str = "1.31"
    load_balancer_hourly: float = 0.0225  # ALB/NLB base; LCU/NLCU excluded
    default_instance_hourly: float = 0.20
    spot_saving_fraction: float = 0.60  # typical Spot discount vs on-demand

    def instance_monthly(self, instance_type: str) -> tuple[float, bool]:
        """Return (monthly USD, known?) — unknown types use the default."""
        hourly = self.instance_hourly.get(instance_type)
        if hourly is None:
            return self.default_instance_hourly * HOURS_PER_MONTH, False
        return hourly * HOURS_PER_MONTH, True

    def volume_monthly(self, volume_type: str, size_gib: float) -> float:
        rate = self.ebs_gib_month.get(volume_type, self.ebs_gib_month["gp3"])
        return rate * size_gib


def load_pricing(path: str | Path | None) -> Pricing:
    """Load pricing, applying a JSON override file when given.

    Override format mirrors the dataclass fields, e.g.
    ``{"instance_hourly": {"m5.xlarge": 0.15}, "min_standard_version": "1.32"}``
    """
    pricing = Pricing()
    if path is None:
        return pricing
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("pricing override must be a JSON object")
    for key, value in data.items():
        if key in ("instance_hourly", "ebs_gib_month"):
            if not isinstance(value, dict):
                raise ValueError(f"pricing override {key!r} must be an object")
            getattr(pricing, key).update(
                {str(k): float(v) for k, v in value.items()})
        elif hasattr(pricing, key):
            setattr(pricing, key, value)
        else:
            raise ValueError(f"unknown pricing override key: {key!r}")
    return pricing
