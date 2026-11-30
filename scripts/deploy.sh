#!/usr/bin/env bash
# deploy.sh REVISION: apply what REVISION runs to production and wait for every rollout. Runs on the team's runner
# inside the cluster, as team-operator.
set -euo pipefail
revision=$1 namespace=dexcarehealth-otel-demo
python3 scripts/storefront.py render "$revision" > /tmp/storefront.yaml
kubectl -n "$namespace" apply -f /tmp/storefront.yaml
# Five minutes for everything to roll out (the machine is small and some services start slowly); what did not is named.
end=$(( $(date +%s) + 300 )) failed=()
for workload in $(kubectl -n "$namespace" get -f /tmp/storefront.yaml -o name | grep -E '^(deployment|daemonset)'); do
  left=$(( end - $(date +%s) )); [ "$left" -gt 5 ] || left=5
  kubectl -n "$namespace" rollout status "$workload" --timeout="${left}s" || failed+=("${workload#*/}")
done
if [ ${#failed[@]} -gt 0 ]; then
  echo "::error::Did not roll out: ${failed[*]}"
  kubectl -n "$namespace" get pods
  exit 1
fi
echo "Production runs $revision."
