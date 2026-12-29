# eks-cost-optimizer — by Ayomide Olaniran Timothy (@Ayomide9ja)
"""Cost-waste rules over an EKS snapshot.

Design choices worth defending in review:

* Read-only and advisory. Nothing here scales, deletes or mutates; every
  finding carries a recommendation a human applies through their normal
  change process (Terraform, Karpenter/Cluster Autoscaler config, …).
* Savings are estimates from ``pricing.py`` and labelled with a confidence.
  Removal findings (idle node, orphan volume, idle load balancer, gp2→gp3)
  count toward the headline total; migration opportunities (Graviton,
  Spot) overlap with them, so they are reported separately instead of
  double-counting the same node.
* Utilisation uses *requests* for nodes (what the scheduler reserved) and
  *p95 usage vs requests* for workloads (what right-sizing should target).
  Averages hide peaks; p95 is the number I trust for a sizing decision.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .models import SEVERITY_RANK, Finding, Snapshot
from .pricing import GRAVITON_EQUIVALENT, HOURS_PER_MONTH, Pricing

# Thresholds, named so they are easy to argue with and tune.
IDLE_NODE_CPU_FRACTION = 0.10
IDLE_NODE_MEM_FRACTION = 0.15
LOW_UTIL_NODE_FRACTION = 0.25
OVERPROVISIONED_RATIO = 0.30  # p95 usage below 30% of request
MIN_REPLICAS_FOR_RIGHTSIZE = 2
NON_PROD_MARKERS = ("dev", "staging", "stage", "test", "sandbox", "nonprod",
                    "non-prod")


@dataclass
class Analysis:
    findings: list[Finding] = field(default_factory=list)
    unknown_instance_types: list[str] = field(default_factory=list)
    estimated_monthly_spend_usd: float = 0.0

    @property
    def headline_saving_usd(self) -> float:
        return sum(f.monthly_saving_usd for f in self.findings
                   if f.counts_toward_total)

    @property
    def opportunity_saving_usd(self) -> float:
        return sum(f.monthly_saving_usd for f in self.findings
                   if not f.counts_toward_total)

    def by_severity(self) -> dict[str, int]:
        counts = {name: 0 for name in SEVERITY_RANK}
        for finding in self.findings:
            counts[finding.severity] += 1
        return counts


def _num(item: dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(item.get(key, default) or 0)
    except (TypeError, ValueError):
        return default


def _version_tuple(version: str) -> tuple[int, ...]:
    parts = []
    for chunk in str(version).strip().lstrip("v").split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def analyze(snapshot: Snapshot, pricing: Pricing | None = None) -> Analysis:
    pricing = pricing or Pricing()
    result = Analysis()
    unknown: set[str] = set()

    def node_monthly(instance_type: str) -> float:
        monthly, known = pricing.instance_monthly(instance_type)
        if not known and instance_type:
            unknown.add(instance_type)
        return monthly

    _check_clusters(snapshot, pricing, result)
    _check_nodegroups(snapshot, pricing, result, node_monthly)
    _check_nodes(snapshot, pricing, result, node_monthly)
    _check_workloads(snapshot, result)
    _check_volumes(snapshot, pricing, result)
    _check_load_balancers(snapshot, pricing, result)

    result.unknown_instance_types = sorted(unknown)
    result.estimated_monthly_spend_usd = _estimated_spend(
        snapshot, pricing, node_monthly)
    result.findings.sort(
        key=lambda f: (SEVERITY_RANK[f.severity], -f.monthly_saving_usd,
                       f.rule_id, f.resource))
    return result


def _estimated_spend(snapshot, pricing, node_monthly) -> float:
    total = len(snapshot.clusters) * pricing.eks_control_plane_hourly \
        * HOURS_PER_MONTH
    for group in snapshot.nodegroups():
        types = group.get("instance_types") or []
        if types:
            total += node_monthly(str(types[0])) * _num(group, "desired")
    for volume in snapshot.volumes:
        if volume.get("state") == "in-use":
            total += pricing.volume_monthly(
                str(volume.get("type", "gp3")), _num(volume, "size_gib"))
    total += len(snapshot.load_balancers) * pricing.load_balancer_hourly \
        * HOURS_PER_MONTH
    return total


def _check_clusters(snapshot, pricing, result) -> None:
    minimum = _version_tuple(pricing.min_standard_version)
    premium = (pricing.eks_extended_support_hourly
               - pricing.eks_control_plane_hourly) * HOURS_PER_MONTH
    for cluster in snapshot.clusters:
        version = str(cluster.get("version", ""))
        if version and _version_tuple(version) < minimum:
            result.findings.append(Finding(
                rule_id="eks-extended-support",
                severity="medium",
                category="version",
                resource=f"cluster/{cluster.get('name', '?')}",
                title=f"Kubernetes {version} may be in extended support",
                detail=(f"Version {version} is older than the configured "
                        f"standard-support floor {pricing.min_standard_version}. "
                        "Extended support bills the control plane at a higher "
                        "hourly rate; verify the current support window in the "
                        "AWS documentation."),
                recommendation="Plan the control-plane and node upgrade to a "
                               "standard-support version.",
                monthly_saving_usd=max(premium, 0.0),
                confidence="low",
            ))


def _is_non_prod(group: dict[str, Any]) -> bool:
    labels = group.get("labels") or {}
    haystack = " ".join(
        [str(group.get("name", "")), str(group.get("cluster", ""))]
        + [f"{k}={v}" for k, v in labels.items()]).lower()
    return any(marker in haystack for marker in NON_PROD_MARKERS)


def _check_nodegroups(snapshot, pricing, result, node_monthly) -> None:
    for group in snapshot.nodegroups():
        name = str(group.get("name", "?"))
        resource = f"nodegroup/{group.get('cluster', '?')}/{name}"
        types = [str(t) for t in (group.get("instance_types") or [])]
        desired = _num(group, "desired")
        minimum = _num(group, "min")
        capacity = str(group.get("capacity_type", "ON_DEMAND")).upper()
        azs = group.get("azs") or []

        if desired and minimum >= desired:
            result.findings.append(Finding(
                rule_id="nodegroup-min-floor",
                severity="low",
                category="scaling",
                resource=resource,
                title="Node group cannot scale in (min >= desired)",
                detail=(f"min={int(minimum)} desired={int(desired)}: the "
                        "autoscaler has no room to remove nodes when load "
                        "drops, so nights and weekends cost the same as peak."),
                recommendation="Lower the minimum (keeping enough nodes for "
                               "system DaemonSets and AZ spread) and let the "
                               "autoscaler scale in.",
                confidence="high",
            ))

        if desired >= 2 and len(azs) == 1:
            result.findings.append(Finding(
                rule_id="nodegroup-single-az",
                severity="low",
                category="reliability",
                resource=resource,
                title="Multi-node group pinned to a single AZ",
                detail=(f"{int(desired)} nodes in one AZ ({azs[0]}): an AZ "
                        "event takes the whole group, and cross-AZ traffic "
                        "from pods elsewhere still bills."),
                recommendation="Spread the node group across at least two AZs "
                               "unless a workload genuinely requires locality.",
                confidence="high",
            ))

        if types and desired:
            monthly_each = node_monthly(types[0])
            equivalent = GRAVITON_EQUIVALENT.get(types[0])
            if equivalent and capacity == "ON_DEMAND":
                saving = (monthly_each - node_monthly(equivalent)) * desired
                if saving > 0:
                    result.findings.append(Finding(
                        rule_id="graviton-opportunity",
                        severity="low",
                        category="migration",
                        resource=resource,
                        title=f"{types[0]} has a cheaper Graviton equivalent",
                        detail=(f"{int(desired)} x {types[0]} could move to "
                                f"{equivalent} for roughly "
                                f"${saving:,.0f}/month less at on-demand rates."),
                        recommendation="Test multi-arch (arm64) images for the "
                                       "workloads on this group, then migrate "
                                       "node group by node group.",
                        monthly_saving_usd=saving,
                        confidence="low",
                        counts_toward_total=False,
                    ))
            if capacity == "ON_DEMAND" and _is_non_prod(group):
                saving = monthly_each * desired * pricing.spot_saving_fraction
                result.findings.append(Finding(
                    rule_id="spot-opportunity",
                    severity="low",
                    category="migration",
                    resource=resource,
                    title="Non-production group running on-demand",
                    detail=(f"{int(desired)} x {types[0]} on-demand in what "
                            "looks like a non-production group; Spot typically "
                            "discounts this by ~60%."),
                    recommendation="Move stateless non-prod workloads to a Spot "
                                   "node group with several instance types for "
                                   "capacity diversity.",
                    monthly_saving_usd=saving,
                    confidence="low",
                    counts_toward_total=False,
                ))


def _check_nodes(snapshot, pricing, result, node_monthly) -> None:
    for node in snapshot.nodes:
        name = str(node.get("name", "?"))
        alloc_cpu = _num(node, "allocatable_cpu_millicores")
        alloc_mem = _num(node, "allocatable_memory_mib")
        req_cpu = _num(node, "requested_cpu_millicores")
        req_mem = _num(node, "requested_memory_mib")
        if not alloc_cpu or not alloc_mem:
            continue
        cpu_fraction = req_cpu / alloc_cpu
        mem_fraction = req_mem / alloc_mem
        instance_type = str(node.get("instance_type", ""))
        if (cpu_fraction < IDLE_NODE_CPU_FRACTION
                and mem_fraction < IDLE_NODE_MEM_FRACTION):
            result.findings.append(Finding(
                rule_id="idle-node",
                severity="high",
                category="compute",
                resource=f"node/{name}",
                title=f"Idle node ({instance_type or 'unknown type'})",
                detail=(f"Requests reserve {cpu_fraction:.0%} of CPU and "
                        f"{mem_fraction:.0%} of memory. If this holds outside "
                        "a deploy window, the node is paying to host "
                        "DaemonSets."),
                recommendation="Check for pods pinned by affinity/taints or a "
                               "min-size floor, then let the autoscaler "
                               "remove the node.",
                monthly_saving_usd=node_monthly(instance_type),
                confidence="medium",
            ))
        elif max(cpu_fraction, mem_fraction) < LOW_UTIL_NODE_FRACTION:
            result.findings.append(Finding(
                rule_id="low-utilisation-node",
                severity="medium",
                category="compute",
                resource=f"node/{name}",
                title=f"Low-utilisation node ({instance_type or 'unknown type'})",
                detail=(f"Requests reserve {cpu_fraction:.0%} of CPU and "
                        f"{mem_fraction:.0%} of memory; bin-packing is "
                        "leaving most of this node unused."),
                recommendation="Review scheduler spread constraints and "
                               "workload requests; consolidation may free "
                               "this node.",
                monthly_saving_usd=node_monthly(instance_type) / 2,
                confidence="low",
            ))


def _check_workloads(snapshot, result) -> None:
    for workload in snapshot.workloads:
        namespace = str(workload.get("namespace", "default"))
        name = str(workload.get("name", "?"))
        resource = f"{str(workload.get('kind', 'Deployment')).lower()}/" \
                   f"{namespace}/{name}"
        replicas = _num(workload, "replicas")
        cpu_req = _num(workload, "cpu_request_millicores")
        mem_req = _num(workload, "memory_request_mib")
        cpu_p95 = _num(workload, "cpu_p95_millicores")
        mem_p95 = _num(workload, "memory_p95_mib")

        if replicas and (not cpu_req or not mem_req):
            result.findings.append(Finding(
                rule_id="missing-requests",
                severity="medium",
                category="right-sizing",
                resource=resource,
                title="Workload has no resource requests",
                detail=("Without requests the scheduler cannot bin-pack this "
                        "workload, cost cannot be attributed to it, and it is "
                        "first in line for eviction under node pressure."),
                recommendation="Set CPU/memory requests from observed p95 "
                               "usage plus headroom; set limits deliberately.",
                confidence="high",
            ))
            continue

        if replicas < MIN_REPLICAS_FOR_RIGHTSIZE or not cpu_req or not mem_req:
            continue
        cpu_ratio = cpu_p95 / cpu_req if cpu_p95 else None
        mem_ratio = mem_p95 / mem_req if mem_p95 else None
        ratios = [r for r in (cpu_ratio, mem_ratio) if r is not None]
        if ratios and max(ratios) < OVERPROVISIONED_RATIO:
            suggested_cpu = max(int(cpu_p95 * 1.5), 50)
            suggested_mem = max(int(mem_p95 * 1.5), 64)
            result.findings.append(Finding(
                rule_id="overprovisioned-workload",
                severity="medium",
                category="right-sizing",
                resource=resource,
                title="Requests far above p95 usage",
                detail=(f"{int(replicas)} replicas request {int(cpu_req)}m CPU "
                        f"/ {int(mem_req)}Mi each but p95 usage is "
                        f"{int(cpu_p95)}m / {int(mem_p95)}Mi "
                        f"({max(ratios):.0%} of request). The reserved-but-"
                        "unused capacity is what keeps extra nodes alive."),
                recommendation=(f"Trial requests near {suggested_cpu}m CPU / "
                                f"{suggested_mem}Mi (p95 + 50% headroom), "
                                "watch throttling/OOM signals, then let node "
                                "count follow."),
                confidence="medium",
            ))


def _check_volumes(snapshot, pricing, result) -> None:
    for volume in snapshot.volumes:
        volume_id = str(volume.get("id", "?"))
        size = _num(volume, "size_gib")
        volume_type = str(volume.get("type", "gp3"))
        state = str(volume.get("state", ""))
        if state == "available":
            result.findings.append(Finding(
                rule_id="orphan-volume",
                severity="high" if size >= 100 else "medium",
                category="storage",
                resource=f"volume/{volume_id}",
                title=f"Unattached {volume_type} volume ({int(size)} GiB)",
                detail=("State is 'available' — attached to nothing, still "
                        "billed per GiB-month. Usually a deleted PVC whose "
                        "reclaim policy kept the volume."),
                recommendation="Snapshot it if retention requires, then "
                               "delete; set reclaim policies deliberately.",
                monthly_saving_usd=pricing.volume_monthly(volume_type, size),
                confidence="high",
            ))
        elif state == "in-use" and volume_type == "gp2":
            saving = (pricing.volume_monthly("gp2", size)
                      - pricing.volume_monthly("gp3", size))
            if saving > 0:
                result.findings.append(Finding(
                    rule_id="gp2-to-gp3",
                    severity="low",
                    category="storage",
                    resource=f"volume/{volume_id}",
                    title=f"gp2 volume ({int(size)} GiB) could be gp3",
                    detail=("gp3 is cheaper per GiB and lets IOPS/throughput "
                            "be sized independently of capacity."),
                    recommendation="Modify the volume type to gp3 (online, no "
                                   "downtime) after checking baseline IOPS.",
                    monthly_saving_usd=saving,
                    confidence="high",
                ))


def _check_load_balancers(snapshot, pricing, result) -> None:
    for balancer in snapshot.load_balancers:
        name = str(balancer.get("name", "?"))
        targets = balancer.get("healthy_targets")
        if targets is None:
            continue
        if _num(balancer, "healthy_targets") == 0:
            result.findings.append(Finding(
                rule_id="idle-load-balancer",
                severity="medium",
                category="network",
                resource=f"loadbalancer/{name}",
                title="Load balancer with no healthy targets",
                detail=("The base hourly charge runs whether or not anything "
                        "is behind it (LCU/NLCU charges excluded from this "
                        "estimate). Often a deleted Service whose LB leaked."),
                recommendation="Confirm the owning Service/Ingress is gone, "
                               "then delete the load balancer.",
                monthly_saving_usd=pricing.load_balancer_hourly
                * HOURS_PER_MONTH,
                confidence="medium",
            ))
