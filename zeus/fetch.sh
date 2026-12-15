#!/usr/bin/env bash
# Fetch the newest zeus run into snapshots/<name>/ with tools/lab_fetch.py.
# Run from the repository root; CT 110 may be stopped. Needs Go.
#
#   zeus/fetch.sh zeus-1215 [--role test]
#
# The repository is public, so zeus/redact first drops the labels with the
# machine's serial numbers, UUIDs and disk WWNs. All samples stay.
set -euo pipefail
name=$1; shift
runs=/var/lib/praxas/ct/images/110/subvol-110-disk-0.subvol/root/lab-runs
T=$(mktemp -d ~/tmp/zeus-fetch.XXXXXX); trap 'scratch-rm "$T"' EXIT
export TMPDIR=$T
run=$(ssh zeus "ls $runs | tail -1")
mkdir "$T/$run" "$T/raw" "$T/new"
ssh zeus "tar c -C $runs/$run ." | tar x -C "$T/$run"
tar xzf "$T/$run/prometheus.tar.gz" -C "$T/raw"
snap=$(ls "$T/raw")
mkdir -p "$T/raw/$snap/wal"  # opening the TSDB needs one, a snapshot has none
(cd zeus/redact && go run . "$T/raw/$snap" "$T/new/$snap")
tar czf "$T/$run/prometheus.tar.gz" -C "$T/new" "$snap"
python3 tools/lab_fetch.py "$name" --local --run "$T/$run" --node sut-zeus \
  --cpu-model "Intel(R) Core(TM) i7-8700 CPU @ 3.20GHz" --machine-type "HP EliteDesk 800 G4 SFF" "$@"
sed -i "s|\"fetched_from\": \".*\"|\"fetched_from\": \"zeus:lab-runs/$run/\"|" "snapshots/$name/run.json"
