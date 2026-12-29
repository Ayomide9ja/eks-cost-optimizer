# eks-cost-optimizer — by Ayomide Olaniran Timothy (@Ayomide9ja)
"""Collector mapping tests with fake AWS clients — no credentials, no network."""
from eks_cost_optimizer.collector import collect


class FakeEks:
    def list_clusters(self):
        return {"clusters": ["prod-eks"]}

    def describe_cluster(self, name):
        return {"cluster": {"name": name, "version": "1.32"}}

    def list_nodegroups(self, clusterName):
        return {"nodegroups": ["general"]}

    def describe_nodegroup(self, clusterName, nodegroupName):
        return {"nodegroup": {
            "nodegroupName": nodegroupName,
            "instanceTypes": ["m6g.xlarge"],
            "capacityType": "SPOT",
            "scalingConfig": {"desiredSize": 3, "minSize": 1, "maxSize": 6},
            "subnets": ["subnet-a", "subnet-b"],
            "labels": {"env": "prod"}}}


class FakeEc2:
    def describe_subnets(self):
        return {"Subnets": [
            {"SubnetId": "subnet-a", "AvailabilityZone": "eu-west-1a"},
            {"SubnetId": "subnet-b", "AvailabilityZone": "eu-west-1b"}]}

    def get_paginator(self, name):
        assert name == "describe_volumes"
        return self

    def paginate(self):
        return [{"Volumes": [{
            "VolumeId": "vol-1", "Size": 100, "VolumeType": "gp3",
            "State": "available",
            "Tags": [{"Key": "kubernetes.io/cluster/prod-eks",
                      "Value": "owned"}]}]}]


class FakeElbv2:
    def describe_load_balancers(self):
        return {"LoadBalancers": [{
            "LoadBalancerName": "api", "Type": "network",
            "LoadBalancerArn": "arn:lb"}]}

    def describe_target_groups(self, LoadBalancerArn):
        return {"TargetGroups": [{"TargetGroupArn": "arn:tg"}]}

    def describe_target_health(self, TargetGroupArn):
        return {"TargetHealthDescriptions": [
            {"TargetHealth": {"State": "healthy"}},
            {"TargetHealth": {"State": "unhealthy"}}]}


def test_collect_maps_aws_responses_into_snapshot():
    snapshot = collect(FakeEks(), FakeEc2(), FakeElbv2(),
                       region="eu-west-1", account_label="prod",
                       k8s_export={"nodes": [{"name": "n1"}],
                                   "workloads": [{"name": "api"}]})
    cluster = snapshot.clusters[0]
    assert cluster["version"] == "1.32"
    group = cluster["nodegroups"][0]
    assert group["instance_types"] == ["m6g.xlarge"]
    assert group["capacity_type"] == "SPOT"
    assert group["desired"] == 3 and group["min"] == 1
    # Subnet IDs are resolved to AZ names.
    assert group["azs"] == ["eu-west-1a", "eu-west-1b"]
    assert snapshot.volumes[0]["cluster"] == "prod-eks"
    assert snapshot.load_balancers[0]["healthy_targets"] == 1
    assert snapshot.nodes == [{"name": "n1"}]
    assert snapshot.workloads == [{"name": "api"}]


def test_collect_without_k8s_export_leaves_utilisation_empty():
    snapshot = collect(FakeEks(), FakeEc2(), FakeElbv2())
    assert snapshot.nodes == [] and snapshot.workloads == []
