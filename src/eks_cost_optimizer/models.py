# eks-cost-optimizer — by Ayomide Olaniran Timothy (@Ayomide9ja)
"""Snapshot schema and finding types.

The analyzer works on a plain JSON snapshot so it can run anywhere —
in CI against an exported file, on a laptop, or against the sample data —
with no AWS credentials. ``collector.py`` produces the AWS-side half of a
snapshot from read-only APIs; node/workload utilisation comes from the
Kubernetes side (metrics-server / Container Insights exports) and is merged
in. See examples/sample-snapshot.json for the full shape.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SEVERITIES = ("high", "medium", "low", "info")
SEVERITY_RANK = {name: rank for rank, name in enumerate(SEVERITIES)}


@dataclass
class Finding:
    rule_id: str
    severity: str  # one of SEVERITIES
    category: str
    resource: str
    title: str
    detail: str
    recommendation: str
    monthly_saving_usd: float = 0.0
    confidence: str = "medium"  # high | medium | low
    # Opportunity findings (Graviton, Spot) overlap with removal findings,
    # so they are reported but excluded from the headline total to avoid
    # double-counting the same node twice.
    counts_toward_total: bool = True

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["monthly_saving_usd"] = round(self.monthly_saving_usd, 2)
        return data


@dataclass
class Snapshot:
    region: str = ""
    account_label: str = ""
    generated_at: str = ""
    clusters: list[dict[str, Any]] = field(default_factory=list)
    nodes: list[dict[str, Any]] = field(default_factory=list)
    workloads: list[dict[str, Any]] = field(default_factory=list)
    volumes: list[dict[str, Any]] = field(default_factory=list)
    load_balancers: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Snapshot":
        if not isinstance(data, dict):
            raise ValueError("snapshot must be a JSON object")
        snap = cls(
            region=str(data.get("region", "")),
            account_label=str(data.get("account_label", "")),
            generated_at=str(data.get("generated_at", "")),
        )
        for key in ("clusters", "nodes", "workloads", "volumes",
                    "load_balancers"):
            value = data.get(key, [])
            if not isinstance(value, list) or not all(
                    isinstance(item, dict) for item in value):
                raise ValueError(f"snapshot field {key!r} must be a list of objects")
            setattr(snap, key, value)
        return snap

    @classmethod
    def load(cls, path: str | Path) -> "Snapshot":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def nodegroups(self) -> list[dict[str, Any]]:
        """Flatten nodegroups across clusters, tagging each with its cluster."""
        groups: list[dict[str, Any]] = []
        for cluster in self.clusters:
            for group in cluster.get("nodegroups", []) or []:
                merged = dict(group)
                merged.setdefault("cluster", cluster.get("name", ""))
                groups.append(merged)
        return groups
