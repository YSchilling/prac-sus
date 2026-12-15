#!/usr/bin/env bash
# One measurement on zeus, started on the Proxmox host (not in the container):
#
#   systemd-run --unit=praxas-measure --collect /root/praxas/measure.sh <rounds> <job>...
#   journalctl -fu praxas-measure
#
# Shuts VM 100 (docker) down, switches the CPU to dynamic frequency like the
# lab's default tuning, runs tools/lab_repeat.sh --perf in CT 110, and puts
# both back, also when the run fails or is stopped.
set -uo pipefail
VM=100 CT=110
rounds=$1; shift
jobs=(); for j in "$@"; do jobs+=("/root/prac-sus/workloads/$j.yaml"); done
gov() { for f in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo "$1" >"$f"; done; }
epp() { for f in /sys/devices/system/cpu/cpu*/cpufreq/energy_performance_preference; do echo "$1" >"$f"; done; }
gov_before=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)
vm_before=$(qm status $VM)
restore() {
  gov "$gov_before"; echo "governor back to $gov_before"
  if [[ $vm_before == *running* && $(qm status $VM) != *running* ]]; then qm start $VM && echo "VM $VM started"; fi
}
trap restore EXIT
trap 'exit 1' TERM INT

if [[ $vm_before == *running* ]]; then
  # A clean shutdown only: never cut the power to the databases in there.
  qm shutdown $VM --timeout 300 || { echo "VM $VM did not shut down in 5 min, stopping"; exit 1; }
fi
qm status $VM
gov powersave && epp balance_performance  # intel_pstate's powersave is the dynamic one
echo "governor $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor), $(cat /sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference)"
sleep 60
pct exec $CT -- env PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LC_ALL=C \
  bash /root/prac-sus/tools/lab_repeat.sh --perf "$rounds" "${jobs[@]}"
