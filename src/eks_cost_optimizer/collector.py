# eks-cost-optimizer — by Ayomide Olaniran Timothy (@Ayomide9ja)
"""Collect the AWS-side half of a snapshot with read-only APIs.

EKS/EC2/ELBv2 describe calls cover clusters, node groups, volumes and load
balancers. Node and workload utilisation lives on the Kubernetes side
(metrics-server, Container Insights, or your observability stack), so the
collector merges an exported ``{"nodes": [...], "workloads": [...]}`` JSON
file rather than pretending AWS APIs can see inside the cluster.

boto3 is an optional dependency (``pip install eks-cost-optimizer[aws]``);
clients are injected so the mapping logic is unit-tested with fakes and no
credentials. The IAM policy in examples/iam-policy-readonly.json is the
least-privilege set this module needs.
"""

from __future__ import annotations

from typing import Any

from .models import Snapshot


def collect(eks_client: Any, ec2_client: Any, elbv2_client: Any,
            region: str = "", account_label: str = "",
            k8s_export: dict[str, Any] | None = None) -> Snapshot:
    snapshot = Snapshot(region=region, account_label=account_label)
    snapshot.clusters = _collect_clusters(eks_client, ec2_client)
    snapshot.volumes = _collect_volumes(ec2_client)
    snapshot.load_balancers = _collect_load_balancers(elbv2_client)
    if k8s_export:
        snapshot.nodes = list(k8s_export.get("nodes", []))
        snapshot.workloads = list(k8s_export.get("workloads", []))
    return snapshot


def _collect_clusters(eks: Any, ec2: Any) -> list[dict[str, Any]]:
    # Node groups report subnet IDs; map them to AZs so the single-AZ rule
    # reasons about availability zones, not subnet count.
    subnet_az: dict[str, str] = {}
    for subnet in ec2.describe_subnets().get("Subnets", []):
        subnet_az[subnet.get("SubnetId", "")] = \
            subnet.get("AvailabilityZone", "")
    clusters = []
    for name in eks.list_clusters().get("clusters", []):
        described = eks.describe_cluster(name=name).get("cluster", {})
        groups = []
        for group_name in eks.list_nodegroups(
                clusterName=name).get("nodegroups", []):
            group = eks.describe_nodegroup(
                clusterName=name, nodegroupName=group_name).get("nodegroup", {})
            scaling = group.get("scalingConfig", {}) or {}
            groups.append({
                "name": group.get("nodegroupName", group_name),
                "instance_types": group.get("instanceTypes", []),
                "capacity_type": group.get("capacityType", "ON_DEMAND"),
                "desired": scaling.get("desiredSize", 0),
                "min": scaling.get("minSize", 0),
                "max": scaling.get("maxSize", 0),
                "azs": sorted({subnet_az.get(subnet, subnet)
                               for subnet in group.get("subnets", [])}),
                "labels": group.get("labels", {}) or {},
            })
        clusters.append({
            "name": described.get("name", name),
            "version": described.get("version", ""),
            "nodegroups": groups,
        })
    return clusters


def _collect_volumes(ec2: Any) -> list[dict[str, Any]]:
    volumes = []
    paginator = ec2.get_paginator("describe_volumes")
    for page in paginator.paginate():
        for volume in page.get("Volumes", []):
            tags = {tag.get("Key", ""): tag.get("Value", "")
                    for tag in volume.get("Tags", []) or []}
            cluster = next(
                (key.removeprefix("kubernetes.io/cluster/") for key in tags
                 if key.startswith("kubernetes.io/cluster/")), "")
            volumes.append({
                "id": volume.get("VolumeId", ""),
                "size_gib": volume.get("Size", 0),
                "type": volume.get("VolumeType", ""),
                "state": volume.get("State", ""),
                "cluster": cluster,
            })
    return volumes


def _collect_load_balancers(elbv2: Any) -> list[dict[str, Any]]:
    balancers = []
    for balancer in elbv2.describe_load_balancers().get("LoadBalancers", []):
        healthy = 0
        arn = balancer.get("LoadBalancerArn", "")
        for group in elbv2.describe_target_groups(
                LoadBalancerArn=arn).get("TargetGroups", []):
            health = elbv2.describe_target_health(
                TargetGroupArn=group.get("TargetGroupArn", ""))
            healthy += sum(
                1 for target in health.get("TargetHealthDescriptions", [])
                if (target.get("TargetHealth", {}) or {}).get("State")
                == "healthy")
        balancers.append({
            "name": balancer.get("LoadBalancerName", ""),
            "type": balancer.get("Type", ""),
            "healthy_targets": healthy,
        })
    return balancers


def collect_from_aws(region: str, account_label: str = "",
                     k8s_export: dict[str, Any] | None = None) -> Snapshot:
    """Build real boto3 clients (imported lazily) and collect."""
    try:
        import boto3
    except ImportError as exc:  # pragma: no cover - exercised by users
        raise RuntimeError(
            "boto3 is required for live collection: "
            "pip install 'eks-cost-optimizer[aws]'") from exc
    session = boto3.session.Session(region_name=region or None)
    return collect(
        session.client("eks"), session.client("ec2"),
        session.client("elbv2"), region=region,
        account_label=account_label, k8s_export=k8s_export)
