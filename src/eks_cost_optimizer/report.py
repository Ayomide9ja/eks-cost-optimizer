# eks-cost-optimizer — by Ayomide Olaniran Timothy (@Ayomide9ja)
"""Markdown and JSON rendering of an Analysis."""

from __future__ import annotations

import json

from .analyzer import Analysis
from .models import Snapshot


def _money(value: float) -> str:
    return f"${value:,.2f}"


def render_json(snapshot: Snapshot, analysis: Analysis) -> str:
    payload = {
        "region": snapshot.region,
        "account_label": snapshot.account_label,
        "generated_at": snapshot.generated_at,
        "estimated_monthly_spend_usd": round(
            analysis.estimated_monthly_spend_usd, 2),
        "headline_monthly_saving_usd": round(analysis.headline_saving_usd, 2),
        "opportunity_monthly_saving_usd": round(
            analysis.opportunity_saving_usd, 2),
        "findings_by_severity": analysis.by_severity(),
        "unknown_instance_types": analysis.unknown_instance_types,
        "findings": [finding.to_dict() for finding in analysis.findings],
    }
    return json.dumps(payload, indent=2) + "\n"


def render_markdown(snapshot: Snapshot, analysis: Analysis) -> str:
    counts = analysis.by_severity()
    lines: list[str] = []
    lines.append("# EKS cost report")
    lines.append("")
    meta = " · ".join(part for part in [
        snapshot.account_label,
        snapshot.region,
        snapshot.generated_at,
    ] if part)
    if meta:
        lines.append(meta)
        lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    lines.append(f"| Estimated monthly spend in scope | "
                 f"{_money(analysis.estimated_monthly_spend_usd)} |")
    lines.append(f"| Identified saving (removal / right-sizing) | "
                 f"{_money(analysis.headline_saving_usd)} / month |")
    lines.append(f"| Migration opportunity (Graviton / Spot, overlaps above) | "
                 f"{_money(analysis.opportunity_saving_usd)} / month |")
    lines.append(f"| Findings | {len(analysis.findings)} "
                 f"({counts['high']} high, {counts['medium']} medium, "
                 f"{counts['low']} low) |")
    lines.append("")
    lines.append("Savings are estimates from the editable price table in "
                 "`pricing.py` (on-demand rates, 730 h/month, load-balancer "
                 "capacity units excluded). Treat them as directional: "
                 "confirm against Cost Explorer before committing to a "
                 "number.")
    if analysis.unknown_instance_types:
        lines.append("")
        lines.append("> No price on file for instance type(s) "
                     + ", ".join(f"`{t}`" for t in analysis.unknown_instance_types)
                     + " — a default rate was used. Add them via "
                       "`--pricing` for accurate figures.")
    lines.append("")
    lines.append("## Findings")
    lines.append("")
    if not analysis.findings:
        lines.append("No waste found by the current rules. Either this "
                     "cluster is genuinely tight, or the snapshot is missing "
                     "the utilisation data the rules need — check that nodes "
                     "and workloads are populated.")
        lines.append("")
        return "\n".join(lines)
    lines.append("| Severity | Resource | Finding | Est. saving/mo | Confidence |")
    lines.append("|---|---|---|---|---|")
    for finding in analysis.findings:
        saving = _money(finding.monthly_saving_usd) \
            if finding.monthly_saving_usd else "—"
        if not finding.counts_toward_total and finding.monthly_saving_usd:
            saving += " *"
        lines.append(f"| {finding.severity} | `{finding.resource}` | "
                     f"{finding.title} | {saving} | {finding.confidence} |")
    lines.append("")
    lines.append("\\* Migration opportunity; excluded from the headline total "
                 "because it overlaps with removal findings on the same nodes.")
    lines.append("")
    lines.append("## Detail")
    for finding in analysis.findings:
        lines.append("")
        lines.append(f"### [{finding.severity}] {finding.title}")
        lines.append("")
        lines.append(f"- Resource: `{finding.resource}` "
                     f"(rule `{finding.rule_id}`, {finding.category})")
        if finding.monthly_saving_usd:
            lines.append(f"- Estimated saving: "
                         f"{_money(finding.monthly_saving_usd)} / month "
                         f"(confidence: {finding.confidence})")
        lines.append(f"- Why: {finding.detail}")
        lines.append(f"- Action: {finding.recommendation}")
    lines.append("")
    lines.append("## Method")
    lines.append("")
    lines.append("Node utilisation compares scheduler *requests* with "
                 "allocatable capacity; workload right-sizing compares p95 "
                 "usage with requests. Nothing in this tool mutates AWS or "
                 "Kubernetes state — apply changes through your normal "
                 "Terraform / GitOps process and re-run to verify.")
    lines.append("")
    return "\n".join(lines)
