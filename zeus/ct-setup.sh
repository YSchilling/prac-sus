#!/usr/bin/env bash
# Runs inside the LXC container (CT 110 on zeus). Installs k3s as a single
# node "sut-zeus" with the label role=sut. Safe to run again.
set -euo pipefail
export PATH=$PATH:/usr/local/bin LC_ALL=C

# LXC overlays /proc/stat, /proc/diskstats, /proc/cpuinfo, /sys/devices/system/cpu
# and others with lxcfs, which reports the container's share only. A power
# model needs the whole machine's counters, as RAPL measures the whole
# machine, so the overlays go away before k3s starts.
# kubelet also needs shared mount propagation.
cat > /usr/local/sbin/host-view <<'SCRIPT'
#!/bin/sh
set -e
awk '$3 == "fuse.lxcfs" {print $2}' /proc/mounts | while read -r m; do umount "$m"; done
! grep -q fuse.lxcfs /proc/mounts
mount --make-rshared /
SCRIPT
chmod 755 /usr/local/sbin/host-view
cat > /etc/systemd/system/host-view.service <<'UNIT'
[Unit]
Description=Show the host's /proc and /sys counters instead of lxcfs
Before=k3s.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/host-view
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable host-view.service
systemctl restart host-view.service

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq && apt-get install -y -qq --no-install-recommends curl ca-certificates iptables >/dev/null
# Nothing but the workload should run during a measurement.
systemctl disable --now apt-daily.timer apt-daily-upgrade.timer man-db.timer e2scrub_all.timer dpkg-db-backup.timer \
  motd-news.timer fstrim.timer logrotate.timer 2>/dev/null || true

curl -sfL https://get.k3s.io | INSTALL_K3S_CHANNEL=stable sh -s - server \
  --node-name sut-zeus --node-label role=sut \
  --disable traefik --disable servicelb --disable metrics-server \
  --write-kubeconfig-mode 600
systemctl restart k3s  # the installer leaves a stopped k3s stopped if nothing changed
for _ in $(seq 60); do kubectl get node sut-zeus >/dev/null 2>&1 && break; sleep 3; done
kubectl wait --for=condition=Ready node/sut-zeus --timeout=180s
curl -sfL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash >/dev/null
mkdir -p ~/.kube && ln -sf /etc/rancher/k3s/k3s.yaml ~/.kube/config
helm version --short; k3s --version
