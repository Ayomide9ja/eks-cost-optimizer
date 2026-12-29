# eks-cost-optimizer

Find the money an EKS cluster is wasting — idle nodes, workloads requesting
far more than they use, orphaned EBS volumes, leaked load balancers, node
groups that can never scale in — and price each finding in estimated
dollars per month, so the fix can be prioritised instead of guessed at.
Read-only and advisory: it never scales, deletes or mutates anything.

I'm Ayomide Olaniran Timothy ([@Ayomide9ja](https://github.com/Ayomide9ja)),
an AWS Cloud / DevOps engineer. I build EKS platforms with Terraform (see
[terraform-aws-eks-platform](https://github.com/Ayomide9ja/terraform-aws-eks-platform));
this is the other half of that job — going back over a running cluster and
asking what it is paying for that nobody is using. It pairs with
[cloudwatch-incident-automation](https://github.com/Ayomide9ja/cloudwatch-incident-automation)
for the observability side.

## How it works

```mermaid
flowchart LR
    AWS["AWS read-only APIs<br/>EKS · EC2 · ELBv2"] --> COL["collect<br/>(optional, boto3)"]
    K8S["Kubernetes export<br/>node requests · workload p95"] --> COL
    COL --> SNAP["snapshot.json"]
    SNAP --> AN["analyze<br/>12 rules · editable price table"]
    AN --> MD["Markdown report"]
    AN --> JSON["JSON + --fail-on gate<br/>for scheduled CI"]
```

The analyzer works on a plain JSON snapshot, so it runs anywhere with no
AWS credentials — in CI against an exported file, or against the sample
data in this repo. Live collection is an optional extra; the AWS APIs cover
clusters, node groups, volumes and load balancers, while node/workload
utilisation comes from the Kubernetes side (metrics-server, Container
Insights, or your observability stack) and is merged in.

## Quick start

```bash
git clone https://github.com/Ayomide9ja/eks-cost-optimizer.git
cd eks-cost-optimizer
pip install .

# Run it against the sample snapshot (planted waste, no real resources)
eks-cost-optimizer analyze examples/sample-snapshot.json

# Machine-readable output, failing CI if high-severity waste appears
eks-cost-optimizer analyze snapshot.json --format json --fail-on high

# Collect a real snapshot (read-only; policy in examples/)
pip install '.[aws]'
eks-cost-optimizer collect --region eu-west-1 \
    --merge k8s-export.json -o snapshot.json
eks-cost-optimizer analyze snapshot.json -o report.md
```

Or with Docker:

```bash
docker build -t eks-cost-optimizer .
docker run --rm -v "$PWD:/data" eks-cost-optimizer \
    analyze /data/examples/sample-snapshot.json
```

## What it flags

| Rule | Signal | Saving basis |
|---|---|---|
| `idle-node` | Requests reserve <10% CPU and <15% memory | Whole node, monthly |
| `low-utilisation-node` | Requests reserve <25% of the node | Half node (low confidence) |
| `overprovisioned-workload` | p95 usage <30% of requests | Enabler — frees nodes, not double-counted |
| `missing-requests` | No CPU/memory requests set | — (bin-packing / attribution blind spot) |
| `nodegroup-min-floor` | `min >= desired`, autoscaler cannot scale in | — |
| `nodegroup-single-az` | Multi-node group in one AZ | — (reliability) |
| `orphan-volume` | EBS volume `available`, attached to nothing | Per-GiB-month |
| `gp2-to-gp3` | In-use gp2 volume | gp2→gp3 price difference |
| `idle-load-balancer` | Zero healthy targets | Base hourly charge |
| `eks-extended-support` | Kubernetes version below the standard-support floor | Extended-support premium |
| `graviton-opportunity` | x86 node group with an arm64 equivalent | ~20% of node cost * |
| `spot-opportunity` | Non-prod node group on on-demand | ~60% of node cost * |

\* Migration opportunities overlap with removal findings on the same nodes,
so they are reported separately and excluded from the headline total rather
than double-counted. Full rule catalogue, thresholds and false-positive
notes: [docs/findings.md](docs/findings.md). Design decisions:
[docs/decisions.md](docs/decisions.md). A generated report from the sample
data: [examples/sample-report.md](examples/sample-report.md).

## Honest limits

- **Prices are estimates.** The table in `pricing.py` holds rounded
  on-demand rates; Savings Plans, Spot prices, region and discounts move
  the real number. Override with `--pricing overrides.json`, and confirm
  against Cost Explorer before committing to a figure.
- **One snapshot is a photograph, not a film.** An "idle" node at 03:00
  may be a batch node at 09:00. Collect at a representative time, or
  better, feed p95 utilisation over a week.
- **It recommends; you apply.** Changes go through your normal Terraform /
  GitOps process, then you re-run to verify the saving landed.
- Unknown instance types use a default rate and are named in the report —
  never silently priced.

## Development

```bash
pip install -e '.[dev]'
pytest            # analyzer, collector (fake AWS clients), CLI, reports
```

No runtime dependencies for the analyzer itself (Python 3.11+ standard
library); boto3 is only needed for `collect`.

## Licence

MIT — see [LICENSE](LICENSE).
