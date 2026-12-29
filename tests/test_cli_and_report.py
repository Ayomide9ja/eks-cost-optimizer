# eks-cost-optimizer — by Ayomide Olaniran Timothy (@Ayomide9ja)
import json
from pathlib import Path

import pytest

from eks_cost_optimizer.analyzer import analyze
from eks_cost_optimizer.cli import main
from eks_cost_optimizer.models import Snapshot
from eks_cost_optimizer.pricing import load_pricing
from eks_cost_optimizer.report import render_json, render_markdown

SAMPLE = Path(__file__).parent.parent / "examples" / "sample-snapshot.json"


def test_sample_snapshot_produces_expected_rules():
    analysis = analyze(Snapshot.load(SAMPLE))
    found = {finding.rule_id for finding in analysis.findings}
    assert found == {
        "eks-extended-support", "nodegroup-min-floor", "nodegroup-single-az",
        "graviton-opportunity", "spot-opportunity", "idle-node",
        "low-utilisation-node", "overprovisioned-workload",
        "missing-requests", "orphan-volume", "gp2-to-gp3",
        "idle-load-balancer",
    }
    assert analysis.headline_saving_usd > 0
    assert analysis.estimated_monthly_spend_usd > analysis.headline_saving_usd


def test_markdown_report_has_summary_and_caveats():
    snapshot = Snapshot.load(SAMPLE)
    report = render_markdown(snapshot, analyze(snapshot))
    assert "# EKS cost report" in report
    assert "Identified saving" in report
    assert "directional" in report
    assert "idle-node" in report


def test_json_report_is_machine_readable():
    snapshot = Snapshot.load(SAMPLE)
    payload = json.loads(render_json(snapshot, analyze(snapshot)))
    assert payload["findings_by_severity"]["high"] >= 2
    assert payload["headline_monthly_saving_usd"] > 0
    assert all("rule_id" in finding for finding in payload["findings"])


def test_cli_analyze_and_fail_on_gate(capsys):
    assert main(["analyze", str(SAMPLE)]) == 0
    assert "EKS cost report" in capsys.readouterr().out
    # Sample data contains high-severity waste, so the gate must trip.
    assert main(["analyze", str(SAMPLE), "--fail-on", "high"]) == 2
    capsys.readouterr()


def test_cli_missing_file_is_clean_error(capsys):
    assert main(["analyze", "does-not-exist.json"]) == 1
    assert "error:" in capsys.readouterr().err


def test_pricing_override_merges_and_rejects_unknown_keys(tmp_path):
    override = tmp_path / "pricing.json"
    override.write_text(json.dumps(
        {"instance_hourly": {"m5.xlarge": 0.10},
         "min_standard_version": "1.32"}))
    pricing = load_pricing(override)
    assert pricing.instance_monthly("m5.xlarge") == (0.10 * 730, True)
    assert pricing.instance_monthly("m5.large")[1] is True  # defaults kept
    assert pricing.min_standard_version == "1.32"

    override.write_text(json.dumps({"nonsense": 1}))
    with pytest.raises(ValueError):
        load_pricing(override)


def test_snapshot_validation_rejects_bad_shapes():
    with pytest.raises(ValueError):
        Snapshot.from_dict({"nodes": {"not": "a list"}})
    with pytest.raises(ValueError):
        Snapshot.from_dict(["not", "an", "object"])
