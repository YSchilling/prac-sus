# Recording on zeus (bare metal outside the lab)

zeus is an HP EliteDesk 800 G4 SFF (Intel i7-8700, 6 cores / 12 threads, 32 GB)
running Proxmox. CT 110 (`praxas-sut`, privileged LXC, normally stopped) holds
a single-node k3s, node `sut-zeus`, with the lab's kube-prometheus-stack 82.0.0
and Kepler v0.11.4. `ct-setup.sh` hides lxcfs, so node-exporter and Kepler see
the whole machine's counters, as RAPL does.

Another run (VM 100 `docker`, the home services, is down
meanwhile and started again at the end; one round of all six takes 1 h 50 min):

```sh
bash zeus/deploy.sh    # only after changing workloads/ or zeus/measure.sh
ssh zeus 'pct start 110; sleep 90; systemd-run --unit=praxas-measure --collect \
    /root/praxas/measure.sh 1 cpu-bound memory-bound io-bound sqlite-app image-app mixed'
ssh zeus 'pct shutdown 110'  # when runs.log ends with "done"
zeus/fetch.sh zeus-<date> --role test    # needs Go
```

`fetch.sh` removes the machine's serial numbers, UUIDs and disk WWNs from the
metrics (`redact/`), because this repository is public. No sample is dropped.

`deploy.sh` needs CT 110 running. k3s sets `vm.overcommit_memory`, `kernel.panic`
and `kernel.panic_on_oops` for the whole host; the values from before are in
zeus:/root/praxas/sysctl-before.txt.

Differences from the lab's SUTs:

- The CPU holds 65 W package power over time (PL1, 28 s window) and up to 122 W
  briefly. From 50 % load on, package power stays at 65 W and the clock falls
  instead (4.3 GHz at 25 %, 3.7 GHz at 100 %).
- 12 threads, not 20: cpu-bound keeps its percentages, mixed's all-high phase
  runs 5+5 workers instead of 8+8. memory-bound is unchanged (8 workers).
- Control plane and Prometheus run on the measured machine.
- Governor powersave (intel_pstate, dynamic); the lab has schedutil.

Remove everything: `pct destroy 110`, `pvesm remove praxas`, delete
/var/lib/praxas and /root/praxas.
