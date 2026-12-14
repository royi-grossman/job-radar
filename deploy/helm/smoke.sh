#!/usr/bin/env bash
# End-to-end check of an installed release on a throwaway cluster (synthetic data only).
#
#   smoke.sh run RELEASE [NAMESPACE]        insert a posting, wait until the classifier has
#                                           stored its facts, delete the classifier pod and
#                                           check a second posting is classified too
#   smoke.sh diagnose RELEASE [NAMESPACE]   print pod status, events and logs (no secrets)
#
# Needs the release installed with infra.enabled, so that its Postgres can be reached with
# `kubectl exec`.
set -euo pipefail

mode=${1:?usage: smoke.sh run|diagnose RELEASE [NAMESPACE]}
release=${2:?usage: smoke.sh run|diagnose RELEASE [NAMESPACE]}
namespace=${3:-default}
here=$(cd "$(dirname "$0")" && pwd)
db_user=${DB_USER:-radar_owner}
db_name=${DB_NAME:-radar}
timeout_seconds=${SMOKE_TIMEOUT_SECONDS:-240}
# Makes the names of the synthetic rows unique, so the check can run again on the same cluster.
stamp=${SMOKE_STAMP:-$(date +%s)}

kc() { kubectl --namespace "$namespace" "$@"; }

# The Deployment of one component of the release.
deployment() {
  kc get deployment -l "app.kubernetes.io/instance=$release,app.kubernetes.io/component=$1" \
    -o jsonpath='{.items[0].metadata.name}'
}

sql() {
  kc exec -i "deploy/$postgres" -- psql -X -v ON_ERROR_STOP=1 -U "$db_user" -d "$db_name" -qtA "$@"
}

# Inserts one synthetic posting with its event and prints the posting id.
insert_posting() {
  sql -v "label=$1" -f - <"$here/smoke.sql"
}

# Waits until `psql -c QUERY` prints 1.
wait_for() {
  local what=$1 query=$2 deadline=$((SECONDS + timeout_seconds))
  until [ "$(sql -c "$query" </dev/null)" = "1" ]; do
    if [ "$SECONDS" -ge "$deadline" ]; then
      echo "timed out waiting for: $what" >&2
      return 1
    fi
    sleep 3
  done
  echo "ok: $what"
}

diagnose() {
  echo "::group::pods"
  kc get pods -o wide || true
  echo "::endgroup::"
  echo "::group::jobs"
  kc get jobs || true
  echo "::endgroup::"
  echo "::group::events"
  kc get events --sort-by=.lastTimestamp || true
  echo "::endgroup::"
  for pod in $(kc get pods -o name 2>/dev/null); do
    echo "::group::logs of $pod"
    kc logs "$pod" --all-containers --tail=80 --prefix || true
    kc logs "$pod" --all-containers --tail=40 --prefix --previous 2>/dev/null || true
    echo "::endgroup::"
  done
}

run() {
  postgres=$(deployment postgres)
  classifier=$(deployment classifier)

  local first
  first=$(insert_posting "$stamp-one")
  echo "inserted posting $first"
  wait_for "the event of posting $first is published by the relay" \
    "SELECT count(*) FROM ops.outbox WHERE key = '$first' AND topic = 'posting.discovered' AND published_at IS NOT NULL"
  wait_for "the classifier stored the facts of posting $first" \
    "SELECT count(*) FROM core.posting_facts WHERE posting_id = $first"

  echo "deleting the classifier pod"
  kc delete pod -l "app.kubernetes.io/instance=$release,app.kubernetes.io/component=classifier" --wait=true
  kc rollout status "deployment/$classifier" --timeout="${timeout_seconds}s"

  local second
  second=$(insert_posting "$stamp-two")
  echo "inserted posting $second"
  wait_for "the classifier recovered and stored the facts of posting $second" \
    "SELECT count(*) FROM core.posting_facts WHERE posting_id = $second"
}

case "$mode" in
  run)
    postgres=""
    run
    ;;
  diagnose) diagnose ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac
