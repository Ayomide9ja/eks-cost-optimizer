# Finding catalogue

Every rule, its threshold, and the false positive to check before acting.
Thresholds are named constants at the top of
`src/eks_cost_optimizer/analyzer.py` — tune them to your estate rather
than treating them as universal truth.

## Compute

### `idle-node` (high)
Requests reserve <10% of allocatable CPU **and** <15% of memory.
Saving: full node-month. *Check first:* pods pinned by node affinity,
taints only this node tolerates, a DaemonSet with host networking, or a
snapshot taken mid-deploy / mid-scale-in.

### `low-utilisation-node` (medium)
The busier of CPU/memory requests is still <25% of allocatable.
Saving: half a node-month at low confidence — consolidation *may* free
the node, it is not guaranteed. *Check first:* topology-spread
constraints deliberately keeping headroom for AZ failure.

### `overprovisioned-workload` (medium)
p95 usage is <30% of requests on both CPU and memory (2+ replicas).
No direct saving claimed: right-sizing is the enabler that lets node
count fall, and counting both would double-count. The recommendation
suggests p95 + 50% headroom as a trial request. *Check first:* seasonal
peaks the p95 window missed, JVM/Go runtime memory behaviour, CPU
throttling already occurring at current limits.

### `missing-requests` (medium)
Running replicas with no CPU or memory requests. The scheduler cannot
bin-pack the workload, cost cannot be attributed to its owner, and it is
evicted first under node pressure. No saving claimed — this is the blind
spot that hides the other findings.

## Scaling and reliability

### `nodegroup-min-floor` (low)
`min >= desired`: the autoscaler can never scale in, so nights and
weekends cost peak price. *Check first:* a floor genuinely required for
system DaemonSets or a stateful workload's quorum.

### `nodegroup-single-az` (low)
2+ desired nodes in a single AZ. Reliability finding, not a saving: one
AZ event takes the group. *Check first:* deliberate data-locality or
licensing constraints.

## Storage and network

### `orphan-volume` (high ≥100 GiB, else medium)
EBS volume in `available` state. Usually a deleted PVC whose reclaim
policy was `Retain`, or a node that died without cleanup. Saving:
per-GiB-month. *Check first:* retention/compliance holds — snapshot
before deleting.

### `gp2-to-gp3` (low)
In-use gp2 volume. gp3 is cheaper per GiB and decouples IOPS/throughput
from size; the type change is online. *Check first:* workloads relying
on gp2 burst credits at small sizes.

### `idle-load-balancer` (medium)
Zero healthy targets across all target groups. The base hourly charge
runs regardless (capacity units excluded from the estimate). Usually a
deleted Service/Ingress whose load balancer leaked. *Check first:* a
service intentionally scaled to zero that will return.

## Version and migration opportunities

### `eks-extended-support` (medium, low confidence)
Cluster version below the configured standard-support floor
(`min_standard_version` in `pricing.py`, overridable). Extended support
bills the control plane at a higher hourly rate; the finding prices the
premium. Support windows move with every release — verify against the
current AWS documentation before quoting the number.

### `graviton-opportunity` (low, excluded from headline total)
On-demand x86 node group with a known arm64 equivalent (~20% cheaper).
*Check first:* every image on the group must be multi-arch, and any
native dependencies need arm64 builds. Migrate group by group.

### `spot-opportunity` (low, excluded from headline total)
Node group that looks non-production (name/labels match dev, staging,
test, sandbox…) running on-demand. Spot typically discounts ~60%.
*Check first:* stateful or long-running batch work that cannot tolerate
interruption; use several instance types for capacity diversity.
