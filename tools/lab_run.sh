#!/usr/bin/env bash
# One lab run, start to finish, from this machine:
# book -> wait for the cluster -> copy -> run -> (build and deploy the model) -> wait -> cancel -> fetch.
#
#   tools/lab_run.sh --sut sut-02 --name lab-1215-cpu --role train [--tuning clean-room] \
#       [--hours 2] [--rounds 1] [--deploy v4] workloads/cpu-bound.yaml workloads/sqlite-app.yaml
#
# Runs for as long as the jobs take, so start it in tmux or with nohup.
# It uses the ssh hosts lab, cp-01 and cp-02 (see the course's ssh config):
# sut-01 is driven from cp-01, sut-02 from cp-02. --deploy TAG builds python/
# into registry.lab:5010/prac-sus/powermodel:TAG on the cp node and deploys
# it with python/deploy/overlays/lab while the jobs run. The booking is
# cancelled as soon as the snapshot is taken; the run stays on the gateway.
# Steps are logged with times to stderr.
set -uo pipefail

sut= name= role= tuning=default hours=2 rounds=1 deploy=
while [[ $# -gt 0 ]]; do
  case $1 in
    --sut) sut=$2; shift 2 ;;
    --name) name=$2; shift 2 ;;
    --role) role=$2; shift 2 ;;
    --tuning) tuning=$2; shift 2 ;;
    --hours) hours=$2; shift 2 ;;
    --rounds) rounds=$2; shift 2 ;;
    --deploy) deploy=$2; shift 2 ;;
    --) shift; break ;;
    -*) echo "unknown option $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
jobs=("$@")
[[ -f tools/lab_run.sh ]] || { echo "run from the repository root" >&2; exit 2; }
[[ $sut =~ ^sut-0[12]$ && -n $name && -n $role && ${#jobs[@]} -gt 0 ]] || {
  echo "usage: $0 --sut sut-01|sut-02 --name <snapshot> --role train|test|locked [--tuning default|clean-room]" >&2
  echo "          [--hours N] [--rounds N] [--deploy TAG] <job.yaml>..." >&2; exit 2; }
for j in "${jobs[@]}"; do [[ -f $j ]] || { echo "no such job file: $j" >&2; exit 2; }; done
[[ -e snapshots/$name ]] && { echo "snapshots/$name already exists" >&2; exit 2; }

cp=cp-${sut#sut-}
log() { echo "$(date +%H:%M:%S) $*" >&2; }
die() { log "FAILED: $*"; [[ -n ${booking:-} ]] && log "booking $booking still active: ssh lab scancel $booking"; exit 1; }

# 1. Book.
log "booking $sut ($tuning, ${hours} h)"
booking=$(ssh lab "lab-book --sut $sut --tuning $tuning --addon observability 1 now $hours" </dev/null | tail -1)
[[ $booking =~ ^[0-9]+$ ]] || die "lab-book answered: $booking"
log "booking $booking"

# 2. Wait until it runs and the cluster's monitoring is up.
for i in $(seq 1 90); do
  state=$(ssh lab "squeue -h -j $booking -o %T" </dev/null)
  [[ -z $state ]] && die "booking $booking ended before it started"
  if [[ $state == RUNNING ]] && ssh -o BatchMode=yes -o ConnectTimeout=10 $cp \
      'kubectl get pods -A 2>/dev/null | grep -i kepler | grep -q Running && kubectl -n monitoring get ds kube-prometheus-stack-prometheus-node-exporter' >/dev/null 2>&1 </dev/null; then
    break
  fi
  [[ $i == 90 ]] && die "cluster not ready after 30 min"
  sleep 20
done
log "cluster ready on $cp"

# 3. Copy what the cp node needs (the gateway's home is shared with it).
ssh lab 'rm -rf prac-sus/powermodel && mkdir -p prac-sus/powermodel' </dev/null || die "ssh lab"
scp -q -r workloads tools lab:prac-sus/ || die "copy workloads"
scp -q python/Dockerfile python/powermodel.py python/coef*.json python/hardware.json lab:prac-sus/powermodel/ || die "copy model"
scp -q -r python/deploy lab:prac-sus/powermodel/ || die "copy deploy"

# 4. Start the jobs, detached on the cp node.
remote_jobs=$(printf 'prac-sus/%s ' "${jobs[@]}")
ssh $cp "nohup setsid bash prac-sus/tools/lab_repeat.sh --perf $rounds $remote_jobs >/dev/null 2>&1 </dev/null & disown" </dev/null
sleep 5
run=$(ssh lab 'ls -td lab-runs/*/ | head -1' </dev/null)
log "run started: $run (${jobs[*]}, $rounds round(s))"

# 5. Optionally build and deploy the model next to the jobs.
if [[ -n $deploy ]]; then
  log "building and deploying powermodel:$deploy"
  ssh $cp "lab-docker start >/dev/null 2>&1; cd prac-sus/powermodel \
    && sed -i 's/newTag: .*/newTag: $deploy/' deploy/overlays/lab/kustomization.yaml \
    && docker build -q -t registry.lab:5010/prac-sus/powermodel:$deploy . >/dev/null \
    && docker push -q registry.lab:5010/prac-sus/powermodel:$deploy >/dev/null \
    && kubectl apply -k deploy/overlays/lab >/dev/null \
    && kubectl -n monitoring rollout status ds/powermodel-python --timeout=180s >/dev/null \
    && kubectl -n monitoring logs ds/powermodel-python 2>&1 | grep -m1 '^hardware:'" </dev/null >&2 \
    || log "deploy FAILED (the run goes on)"
fi

# 6. Wait for the run to end, then free the booking.
while true; do
  last=$(ssh -o ConnectTimeout=15 lab "tail -1 ${run}runs.log" </dev/null 2>/dev/null)
  [[ $last =~ \ done$ ]] && break
  [[ $last =~ FAILED ]] && log "run reports: $last"
  [[ -z $(ssh lab "squeue -h -j $booking -o %T" </dev/null) ]] && die "booking ended before the run finished; see ${run}runs.log"
  sleep 60
done
log "run done"
ssh lab "scancel $booking" </dev/null && log "booking $booking cancelled" && booking=

# 7. Fetch into snapshots/ and register it.
.venv/bin/python tools/lab_fetch.py "$name" --run "$run" --role "$role" || die "lab_fetch"
log "snapshots/$name ready"
