# eks-cost-optimizer — by Ayomide Olaniran Timothy (@Ayomide9ja)
from eks_cost_optimizer.analyzer import analyze
from eks_cost_optimizer.models import Snapshot


def snapshot(**overrides):
    data = {"clusters": [], "nodes": [], "workloads": [], "volumes": [],
            "load_balancers": []}
    data.update(overrides)
    return Snapshot.from_dict(data)


def rules(analysis):
    return [finding.rule_id for finding in analysis.findings]


def test_idle_node_is_high_severity_and_priced():
    analysis = analyze(snapshot(nodes=[{
        "name": "n1", "instance_type": "m5.xlarge",
        "allocatable_cpu_millicores": 4000, "allocatable_memory_mib": 16000,
        "requested_cpu_millicores": 200, "requested_memory_mib": 1000}]))
    assert rules(analysis) == ["idle-node"]
    assert analysis.findings[0].severity == "high"
    assert analysis.headline_saving_usd == 0.192 * 730


def test_busy_node_produces_no_finding():
    analysis = analyze(snapshot(nodes=[{
        "name": "n1", "instance_type": "m5.xlarge",
        "allocatable_cpu_millicores": 4000, "allocatable_memory_mib": 16000,
        "requested_cpu_millicores": 3000, "requested_memory_mib": 12000}]))
    assert analysis.findings == []


def test_node_without_allocatable_data_is_skipped_not_crashed():
    analysis = analyze(snapshot(nodes=[{"name": "n1"}]))
    assert analysis.findings == []


def test_unknown_instance_type_is_flagged_and_uses_default_price():
    analysis = analyze(snapshot(nodes=[{
        "name": "n1", "instance_type": "zz9.huge",
        "allocatable_cpu_millicores": 4000, "allocatable_memory_mib": 16000,
        "requested_cpu_millicores": 0, "requested_memory_mib": 0}]))
    assert analysis.unknown_instance_types == ["zz9.huge"]
    assert analysis.headline_saving_usd == 0.20 * 730


def test_overprovisioned_workload_suggests_p95_plus_headroom():
    analysis = analyze(snapshot(workloads=[{
        "namespace": "checkout", "name": "api", "replicas": 4,
        "cpu_request_millicores": 1000, "memory_request_mib": 2048,
        "cpu_p95_millicores": 200, "memory_p95_mib": 400}]))
    assert rules(analysis) == ["overprovisioned-workload"]
    assert "300m" in analysis.findings[0].recommendation


def test_right_sized_workload_is_quiet():
    analysis = analyze(snapshot(workloads=[{
        "namespace": "checkout", "name": "api", "replicas": 4,
        "cpu_request_millicores": 500, "memory_request_mib": 1024,
        "cpu_p95_millicores": 420, "memory_p95_mib": 800}]))
    assert analysis.findings == []


def test_missing_requests_flagged():
    analysis = analyze(snapshot(workloads=[{
        "namespace": "reports", "name": "export", "replicas": 2,
        "cpu_request_millicores": 0, "memory_request_mib": 0}]))
    assert rules(analysis) == ["missing-requests"]


def test_orphan_volume_and_gp2_migration_priced():
    analysis = analyze(snapshot(volumes=[
        {"id": "vol-1", "size_gib": 200, "type": "gp2", "state": "available"},
        {"id": "vol-2", "size_gib": 500, "type": "gp2", "state": "in-use"},
        {"id": "vol-3", "size_gib": 100, "type": "gp3", "state": "in-use"}]))
    assert rules(analysis) == ["orphan-volume", "gp2-to-gp3"]
    assert analysis.headline_saving_usd == 200 * 0.10 + 500 * 0.02


def test_idle_load_balancer_flagged_only_without_targets():
    analysis = analyze(snapshot(load_balancers=[
        {"name": "used", "healthy_targets": 3},
        {"name": "leaked", "healthy_targets": 0},
        {"name": "unknown"}]))
    assert [f.resource for f in analysis.findings] == ["loadbalancer/leaked"]


def test_nodegroup_rules_and_opportunities_excluded_from_headline():
    analysis = analyze(snapshot(clusters=[{
        "name": "prod", "version": "1.32",
        "nodegroups": [
            {"name": "general", "instance_types": ["m5.xlarge"],
             "capacity_type": "ON_DEMAND", "desired": 4, "min": 4,
             "max": 8, "azs": ["a"], "labels": {"env": "prod"}},
            {"name": "staging", "instance_types": ["m5.large"],
             "capacity_type": "ON_DEMAND", "desired": 2, "min": 1,
             "max": 4, "azs": ["a", "b"], "labels": {"env": "staging"}}]}]))
    found = set(rules(analysis))
    assert {"nodegroup-min-floor", "nodegroup-single-az",
            "graviton-opportunity", "spot-opportunity"} <= found
    # Graviton/Spot overlap with removal savings: reported, not headlined.
    assert analysis.headline_saving_usd == 0
    assert analysis.opportunity_saving_usd > 0


def test_old_kubernetes_version_flags_extended_support_premium():
    analysis = analyze(snapshot(clusters=[
        {"name": "old", "version": "1.29", "nodegroups": []},
        {"name": "current", "version": "1.32", "nodegroups": []}]))
    assert rules(analysis) == ["eks-extended-support"]
    assert analysis.headline_saving_usd == (0.60 - 0.10) * 730


def test_findings_sorted_by_severity_then_saving():
    analysis = analyze(snapshot(
        volumes=[{"id": "v", "size_gib": 50, "type": "gp3",
                  "state": "available"}],
        nodes=[{"name": "n", "instance_type": "m5.xlarge",
                "allocatable_cpu_millicores": 4000,
                "allocatable_memory_mib": 16000,
                "requested_cpu_millicores": 0,
                "requested_memory_mib": 0}]))
    assert rules(analysis) == ["idle-node", "orphan-volume"]
