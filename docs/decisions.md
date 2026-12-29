# Design decisions

**Snapshot in, report out.** The analyzer consumes a JSON snapshot and
needs no credentials, no network and no third-party packages. That makes
it testable against planted-waste sample data, runnable in CI on an
exported file, and safe to point at production data someone else
collected. Live collection (`collect`, boto3) is a separate, optional
step with a least-privilege read-only IAM policy in `examples/`.

**AWS APIs cannot see inside the cluster.** EKS/EC2/ELBv2 describe calls
cover clusters, node groups, volumes and load balancers, but node
requests and workload p95 usage live on the Kubernetes side. Rather than
pretend otherwise, the collector merges a `{"nodes": [...],
"workloads": [...]}` export from metrics-server, Container Insights or
whatever observability stack is already in place.

**Requests for nodes, p95 for workloads.** Node waste is about what the
scheduler *reserved*, so node rules compare requests with allocatable
capacity. Workload right-sizing is about what the workload *uses*, and
averages hide peaks — p95 usage against requests is the ratio that
decides whether a request can safely shrink.

**No double-counting.** Removing an idle node and migrating that same
node to Graviton cannot both save their full amounts. Removal and
right-sizing findings count toward the headline total; Graviton/Spot
opportunities are reported alongside it, marked, and excluded. A smaller
honest number beats a bigger one that collapses in review.

**Prices are data, not code paths.** The price table is a plain editable
module with a JSON override (`--pricing`), because rates differ by
region and discount programme and go stale. Unknown instance types fall
back to a default rate *and are named in the report* — a silent default
would quietly corrupt every total downstream.

**Advisory only.** Nothing here mutates AWS or Kubernetes state. Findings
carry a recommendation a human applies through Terraform/GitOps, then
re-runs the tool to verify. Automated deletion of "idle" resources is
how a cost tool becomes an incident.

**Exit code as a gate.** `--fail-on high` exits 2, so a scheduled CI job
can fail when new high-severity waste appears instead of the report
being read once and forgotten.
