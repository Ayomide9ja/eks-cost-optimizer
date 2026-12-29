# EKS cost report

example production account (sample data, no real resources) · eu-west-1 · 2026-12-29

## Summary

| Metric | Value |
|---|---|
| Estimated monthly spend in scope | $1,215.05 |
| Identified saving (removal / right-sizing) | $621.66 / month |
| Migration opportunity (Graviton / Spot, overlaps above) | $334.19 / month |
| Findings | 13 (2 high, 5 medium, 6 low) |

Savings are estimates from the editable price table in `pricing.py` (on-demand rates, 730 h/month, load-balancer capacity units excluded). Treat them as directional: confirm against Cost Explorer before committing to a number.

## Findings

| Severity | Resource | Finding | Est. saving/mo | Confidence |
|---|---|---|---|---|
| high | `node/ip-10-0-1-13` | Idle node (m5.xlarge) | $140.16 | medium |
| high | `volume/vol-0example00000001` | Unattached gp2 volume (200 GiB) | $20.00 | high |
| medium | `cluster/prod-eks` | Kubernetes 1.30 may be in extended support | $365.00 | low |
| medium | `node/ip-10-0-2-14` | Low-utilisation node (m5.xlarge) | $70.08 | low |
| medium | `loadbalancer/k8s-legacy-portal-0example` | Load balancer with no healthy targets | $16.43 | medium |
| medium | `deployment/reports/nightly-export` | Workload has no resource requests | — | high |
| medium | `deployment/checkout/api` | Requests far above p95 usage | — | medium |
| low | `nodegroup/prod-eks/general` | m5.xlarge has a cheaper Graviton equivalent | $166.44 * | low |
| low | `nodegroup/prod-eks/staging-workers` | Non-production group running on-demand | $126.14 * | low |
| low | `nodegroup/prod-eks/staging-workers` | m5.large has a cheaper Graviton equivalent | $41.61 * | low |
| low | `volume/vol-0example00000002` | gp2 volume (500 GiB) could be gp3 | $10.00 | high |
| low | `nodegroup/prod-eks/general` | Node group cannot scale in (min >= desired) | — | high |
| low | `nodegroup/prod-eks/staging-workers` | Multi-node group pinned to a single AZ | — | high |

\* Migration opportunity; excluded from the headline total because it overlaps with removal findings on the same nodes.

## Detail

### [high] Idle node (m5.xlarge)

- Resource: `node/ip-10-0-1-13` (rule `idle-node`, compute)
- Estimated saving: $140.16 / month (confidence: medium)
- Why: Requests reserve 6% of CPU and 7% of memory. If this holds outside a deploy window, the node is paying to host DaemonSets.
- Action: Check for pods pinned by affinity/taints or a min-size floor, then let the autoscaler remove the node.

### [high] Unattached gp2 volume (200 GiB)

- Resource: `volume/vol-0example00000001` (rule `orphan-volume`, storage)
- Estimated saving: $20.00 / month (confidence: high)
- Why: State is 'available' — attached to nothing, still billed per GiB-month. Usually a deleted PVC whose reclaim policy kept the volume.
- Action: Snapshot it if retention requires, then delete; set reclaim policies deliberately.

### [medium] Kubernetes 1.30 may be in extended support

- Resource: `cluster/prod-eks` (rule `eks-extended-support`, version)
- Estimated saving: $365.00 / month (confidence: low)
- Why: Version 1.30 is older than the configured standard-support floor 1.31. Extended support bills the control plane at a higher hourly rate; verify the current support window in the AWS documentation.
- Action: Plan the control-plane and node upgrade to a standard-support version.

### [medium] Low-utilisation node (m5.xlarge)

- Resource: `node/ip-10-0-2-14` (rule `low-utilisation-node`, compute)
- Estimated saving: $70.08 / month (confidence: low)
- Why: Requests reserve 18% of CPU and 17% of memory; bin-packing is leaving most of this node unused.
- Action: Review scheduler spread constraints and workload requests; consolidation may free this node.

### [medium] Load balancer with no healthy targets

- Resource: `loadbalancer/k8s-legacy-portal-0example` (rule `idle-load-balancer`, network)
- Estimated saving: $16.43 / month (confidence: medium)
- Why: The base hourly charge runs whether or not anything is behind it (LCU/NLCU charges excluded from this estimate). Often a deleted Service whose LB leaked.
- Action: Confirm the owning Service/Ingress is gone, then delete the load balancer.

### [medium] Workload has no resource requests

- Resource: `deployment/reports/nightly-export` (rule `missing-requests`, right-sizing)
- Why: Without requests the scheduler cannot bin-pack this workload, cost cannot be attributed to it, and it is first in line for eviction under node pressure.
- Action: Set CPU/memory requests from observed p95 usage plus headroom; set limits deliberately.

### [medium] Requests far above p95 usage

- Resource: `deployment/checkout/api` (rule `overprovisioned-workload`, right-sizing)
- Why: 6 replicas request 1000m CPU / 2048Mi each but p95 usage is 180m / 520Mi (25% of request). The reserved-but-unused capacity is what keeps extra nodes alive.
- Action: Trial requests near 270m CPU / 780Mi (p95 + 50% headroom), watch throttling/OOM signals, then let node count follow.

### [low] m5.xlarge has a cheaper Graviton equivalent

- Resource: `nodegroup/prod-eks/general` (rule `graviton-opportunity`, migration)
- Estimated saving: $166.44 / month (confidence: low)
- Why: 6 x m5.xlarge could move to m6g.xlarge for roughly $166/month less at on-demand rates.
- Action: Test multi-arch (arm64) images for the workloads on this group, then migrate node group by node group.

### [low] Non-production group running on-demand

- Resource: `nodegroup/prod-eks/staging-workers` (rule `spot-opportunity`, migration)
- Estimated saving: $126.14 / month (confidence: low)
- Why: 3 x m5.large on-demand in what looks like a non-production group; Spot typically discounts this by ~60%.
- Action: Move stateless non-prod workloads to a Spot node group with several instance types for capacity diversity.

### [low] m5.large has a cheaper Graviton equivalent

- Resource: `nodegroup/prod-eks/staging-workers` (rule `graviton-opportunity`, migration)
- Estimated saving: $41.61 / month (confidence: low)
- Why: 3 x m5.large could move to m6g.large for roughly $42/month less at on-demand rates.
- Action: Test multi-arch (arm64) images for the workloads on this group, then migrate node group by node group.

### [low] gp2 volume (500 GiB) could be gp3

- Resource: `volume/vol-0example00000002` (rule `gp2-to-gp3`, storage)
- Estimated saving: $10.00 / month (confidence: high)
- Why: gp3 is cheaper per GiB and lets IOPS/throughput be sized independently of capacity.
- Action: Modify the volume type to gp3 (online, no downtime) after checking baseline IOPS.

### [low] Node group cannot scale in (min >= desired)

- Resource: `nodegroup/prod-eks/general` (rule `nodegroup-min-floor`, scaling)
- Why: min=6 desired=6: the autoscaler has no room to remove nodes when load drops, so nights and weekends cost the same as peak.
- Action: Lower the minimum (keeping enough nodes for system DaemonSets and AZ spread) and let the autoscaler scale in.

### [low] Multi-node group pinned to a single AZ

- Resource: `nodegroup/prod-eks/staging-workers` (rule `nodegroup-single-az`, reliability)
- Why: 3 nodes in one AZ (eu-west-1a): an AZ event takes the whole group, and cross-AZ traffic from pods elsewhere still bills.
- Action: Spread the node group across at least two AZs unless a workload genuinely requires locality.

## Method

Node utilisation compares scheduler *requests* with allocatable capacity; workload right-sizing compares p95 usage with requests. Nothing in this tool mutates AWS or Kubernetes state — apply changes through your normal Terraform / GitOps process and re-run to verify.
