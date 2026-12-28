#!/usr/bin/env bash
# Deploys IMAGE to the MicroShift container started by the "Deploy test"
# workflow and checks the running service. Usage: deploy-test.sh IMAGE
set -euo pipefail

readonly IMAGE=$1
readonly CLUSTER=microshift-okd
readonly NAMESPACE=call-events
readonly EVENT='{"session_id":"call-123","event_type":"call.started"}'
cd "$(dirname "$0")/.."

admin() {
  sudo podman exec -i "$CLUSTER" oc -n "$NAMESPACE" \
    --kubeconfig=/var/lib/microshift/resources/kubeadmin/kubeconfig "$@"
}

# Same permissions as the GitLab deploy job.
deployer() {
  sudo podman exec -i "$CLUSTER" oc -n "$NAMESPACE" --kubeconfig=/dev/null \
    --server=https://localhost:6443 --insecure-skip-tls-verify --token="$TOKEN" "$@"
}

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

check() { # check DESCRIPTION EXPECTED ACTUAL
  [[ $3 == "$2" ]] || fail "$1: expected '$2', got '$3'"
  echo "ok: $1"
}

diagnose() {
  echo "--- diagnostics"
  admin get pods,replicasets,routes -o wide || true
  admin get events --sort-by=.lastTimestamp | tail -30 || true
  admin logs -l app=call-events --tail=20 || true
}
trap 'status=$?; [[ $status == 0 ]] || diagnose; exit $status' EXIT

echo "--- wait for the cluster"
for _ in {1..60}; do
  admin -n openshift-ingress rollout status deployment/router-default --timeout=5s 2>/dev/null && break
  sleep 5
done
admin -n openshift-ingress rollout status deployment/router-default --timeout=5s

echo "--- one-time setup"
admin create namespace "$NAMESPACE"
admin apply -f - < setup/deployer.yaml
TOKEN=$(admin create token gitlab-deployer --duration=1h)
check "deployer cannot read secrets" no "$(admin auth can-i get secrets --as="system:serviceaccount:$NAMESPACE:gitlab-deployer" || true)"

echo "--- deploy"
sed "s|IMAGE_PLACEHOLDER|$IMAGE|" deployment.yaml | deployer apply -f -
deployer apply -f - < service.yaml
deployer apply -f - < route.yaml
deployer rollout status deployment/call-events --timeout=180s

echo "--- security"
check "two pods ready" 2 "$(admin get deployment call-events -o jsonpath='{.status.readyReplicas}')"
check "SCC of both pods" "restricted-v2 restricted-v2" \
  "$(admin get pods -l app=call-events -o jsonpath='{.items[*].metadata.annotations.openshift\.io/scc}')"
uid=$(admin get pods -l app=call-events -o jsonpath='{.items[0].spec.containers[0].securityContext.runAsUser}')
((uid >= 1000000000)) || fail "UID $uid is not from the project's range"
echo "ok: runs as UID $uid"

echo "--- requests through the Route"
host=$(admin get route call-events -o jsonpath='{.spec.host}')
ip=$(sudo podman inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$CLUSTER")
request() { # request PATH [CURL ARGS]; -k: the test cluster has a self-signed certificate
  curl -sk --max-time 5 --resolve "$host:443:$ip" --resolve "$host:80:$ip" "${@:2}" "https://$host$1"
}
status() { request "$1" -o /dev/null -w '%{http_code}' "${@:2}"; }

for _ in {1..30}; do
  [[ $(status /healthz || true) == 200 ]] && break
  sleep 1
done
check "GET /healthz" 200 "$(status /healthz)"
check "HTTP redirects to HTTPS" 302 \
  "$(curl -s -o /dev/null -w '%{http_code}' --resolve "$host:80:$ip" "http://$host/healthz")"
check "invalid event" 400 "$(status /events -d '{bad')"
for _ in {1..20}; do
  [[ $(status /events -d "$EVENT") == 202 ]] || fail "valid event was not accepted"
done
echo "ok: 20 valid events accepted"

# Counters are per pod, so the total is the sum over both pods.
total=0
for pod_ip in $(admin get pods -l app=call-events -o jsonpath='{.items[*].status.podIP}'); do
  stats=$(sudo podman exec "$CLUSTER" curl -s "http://$pod_ip:8080/stats")
  echo "pod $pod_ip: $stats"
  total=$((total + $(jq '."call.started" // 0' <<<"$stats")))
done
check "events counted across pods" 20 "$total"

echo "--- rolling update under load"
results=$(mktemp)
while sleep 0.05; do status /healthz || true; echo; done >"$results" &
load=$!
deployer patch deployment call-events -p \
  '{"spec":{"template":{"metadata":{"annotations":{"test/rollout":"2"}}}}}'
deployer rollout status deployment/call-events --timeout=180s
sleep 8 # until the last old pod has drained
kill "$load"
check "statuses during the update" 200 "$(grep . "$results" | sort -u | xargs)"
echo "ok: $(grep -c . "$results") requests, none failed"

echo "--- failed release and rollback"
deployer set image deployment/call-events call-events=localhost/call-events:missing
if deployer rollout status deployment/call-events --timeout=20s; then
  fail "a release with a missing image succeeded"
fi
check "old pods still serve" 200 "$(status /healthz)"
admin rollout undo deployment/call-events
deployer rollout status deployment/call-events --timeout=120s
check "GET /healthz after rollback" 200 "$(status /healthz)"

echo "All checks passed"
