#!/usr/bin/env bash
# Copy the workloads, adapted to zeus, and the run scripts to zeus.
# Run from the repository root. The lab SUTs have 20 hardware threads, zeus
# has 12: cpu-bound keeps its percentages of the machine, and mixed's
# all-high phase keeps about 80 % busy threads (5+5 of 12, not 8+8 of 20).
set -euo pipefail
T=$(mktemp -d ~/tmp/zeus-deploy.XXXXXX)
mkdir -p "$T/prac-sus/workloads" "$T/prac-sus/tools"
cp workloads/*.yaml "$T/prac-sus/workloads/"; cp tools/lab_repeat.sh "$T/prac-sus/tools/"
sed -i 's/\$((20 \* pct/$((12 * pct/; s/--cpu 20 /--cpu 12 /; s/all 20 threads/all 12 threads/' "$T/prac-sus/workloads/cpu-bound.yaml"
sed -i 's/phase all-high 8 8 32/phase all-high 5 5 32/' "$T/prac-sus/workloads/mixed.yaml"
diff -r workloads "$T/prac-sus/workloads" | grep '^[<>]' || true
tar cz -C "$T" prac-sus | ssh zeus 'cat >/root/praxas/prac-sus.tgz; pct push 110 /root/praxas/prac-sus.tgz /root/prac-sus.tgz; pct exec 110 -- tar xzf /root/prac-sus.tgz -C /root'
scp -q zeus/measure.sh zeus:/root/praxas/; ssh zeus chmod +x /root/praxas/measure.sh
scratch-rm "$T"
