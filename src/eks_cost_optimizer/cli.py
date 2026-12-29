# eks-cost-optimizer — by Ayomide Olaniran Timothy (@Ayomide9ja)
"""Command-line interface.

    eks-cost-optimizer analyze examples/sample-snapshot.json
    eks-cost-optimizer analyze snapshot.json --format json --fail-on high
    eks-cost-optimizer collect --region eu-west-1 --merge k8s-export.json \
        -o snapshot.json

Exit codes: 0 = ran (and any --fail-on gate passed), 2 = gate tripped,
1 = usage/input error. The gate makes the tool usable as a scheduled CI
check that fails when new high-severity waste appears.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analyzer import analyze
from .models import SEVERITIES, SEVERITY_RANK, Snapshot
from .pricing import load_pricing
from .report import render_json, render_markdown


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eks-cost-optimizer",
        description="Report idle and over-provisioned EKS resources with "
                    "estimated monthly savings. Read-only; never mutates "
                    "AWS or Kubernetes state.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze_parser = subparsers.add_parser(
        "analyze", help="analyze a snapshot JSON file")
    analyze_parser.add_argument("snapshot", help="path to snapshot JSON")
    analyze_parser.add_argument("--format", choices=("md", "json"),
                                default="md")
    analyze_parser.add_argument("--pricing",
                                help="JSON file overriding price estimates")
    analyze_parser.add_argument("--fail-on", choices=SEVERITIES,
                                help="exit 2 if a finding at or above this "
                                     "severity exists")
    analyze_parser.add_argument("-o", "--output",
                                help="write the report here instead of stdout")

    collect_parser = subparsers.add_parser(
        "collect", help="collect a snapshot from AWS read-only APIs "
                        "(requires boto3 and credentials)")
    collect_parser.add_argument("--region", default="")
    collect_parser.add_argument("--account-label", default="")
    collect_parser.add_argument(
        "--merge", help="JSON export with nodes/workloads utilisation "
                        "from the Kubernetes side")
    collect_parser.add_argument("-o", "--output",
                                help="write snapshot here instead of stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "analyze":
            return _run_analyze(args)
        return _run_collect(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _emit(text: str, output: str | None) -> None:
    if output:
        Path(output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def _run_analyze(args: argparse.Namespace) -> int:
    snapshot = Snapshot.load(args.snapshot)
    analysis = analyze(snapshot, load_pricing(args.pricing))
    rendered = render_json(snapshot, analysis) if args.format == "json" \
        else render_markdown(snapshot, analysis)
    _emit(rendered, args.output)
    if args.fail_on:
        threshold = SEVERITY_RANK[args.fail_on]
        if any(SEVERITY_RANK[f.severity] <= threshold
               for f in analysis.findings):
            return 2
    return 0


def _run_collect(args: argparse.Namespace) -> int:
    from .collector import collect_from_aws

    k8s_export = None
    if args.merge:
        k8s_export = json.loads(Path(args.merge).read_text(encoding="utf-8"))
    snapshot = collect_from_aws(args.region, args.account_label, k8s_export)
    _emit(json.dumps(snapshot.to_dict(), indent=2) + "\n", args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
