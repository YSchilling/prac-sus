#!/usr/bin/env bash
# Shrink a tools/lab_repeat.sh run's Prometheus snapshot to the run's time range
# and the series the model and tools read, before tools/lab_fetch.py.
#
#   tools/trim_run.sh ~/lab-runs/20261215-1234/ ~/lab-runs/20261215-1234-trim/
#
# For clusters whose Prometheus holds far more than the run, e.g. a long-lived
# kind cluster: there a 1.5 h run came as a 2.2 GB snapshot (51 days of
# history, apiserver and process-exporter series) and trims to about 3 MB.
# Writes a new run directory with the same logs and a small prometheus.tar.gz;
# the original is left alone. Needs about 3x the snapshot's size of free disk
# next to the run (not in /tmp, which is often a small RAM disk).
set -euo pipefail

KEEP='node_.*|container_cpu_usage_seconds_total|kube_pod_info|up'
[[ $# -eq 2 ]] || { echo "usage: $0 <run dir> <new run dir>" >&2; exit 2; }
run=${1%/} out=${2%/}
[[ -f $run/runs.log && -f $run/prometheus.tar.gz ]] || { echo "$run has no runs.log or prometheus.tar.gz" >&2; exit 2; }
[[ -e $out ]] && { echo "$out exists" >&2; exit 2; }

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
promtool=$(ls "$HERE"/.prometheus/prometheus-*/promtool 2>/dev/null | head -1)
[[ -x $promtool ]] || { echo "no promtool: run tools/prom.sh once to fetch Prometheus" >&2; exit 2; }

work=$(mktemp -d "$(dirname "$out")/.trim.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
tar xzf "$run/prometheus.tar.gz" -C "$work"
snap=$(find "$work" -mindepth 1 -maxdepth 1 -type d)
mkdir -p "$snap/wal"  # promtool opens the WAL, which a snapshot does not have

# From a minute before the first job to the snapshot (runs.log's first and last lines).
lo=$(( $(date -d "$(head -1 "$run/runs.log" | cut -d' ' -f1)" +%s) - 60 ))000
hi=$(( $(date -d "$(tail -1 "$run/runs.log" | cut -d' ' -f1)" +%s) + 60 ))000
"$promtool" tsdb dump-openmetrics "$snap" --min-time="$lo" --max-time="$hi" \
  --match="{__name__=~\"$KEEP\"}" >"$work/dump.om"
mkdir -p "$work/new/$(basename "$snap")"
"$promtool" tsdb create-blocks-from openmetrics "$work/dump.om" "$work/new/$(basename "$snap")" >&2

mkdir -p "$out"
find "$run" -maxdepth 1 -type f ! -name prometheus.tar.gz -exec cp {} "$out/" \;
tar czf "$out/prometheus.tar.gz" -C "$work/new" "$(basename "$snap")"
echo "$out: prometheus.tar.gz $(du -h "$run/prometheus.tar.gz" | cut -f1) -> $(du -h "$out/prometheus.tar.gz" | cut -f1)"
