#!/usr/bin/env bash
# Drive the Hotel Reservation frontend through fixed request-rate phases.
#
#   run.sh [full|smoke]        TARGET=http://frontend.hotel-res:5000 by default
#
# Prints "<UTC> <phase> start" marks for tools/lab_windows.py and a final
# "<UTC> done". wrk2 holds each phase's request rate constant (exponential
# inter-arrival times, so requests still come in bursts) and reports the
# achieved rate and latency. Exits nonzero if the app never becomes ready, or
# at the end if a phase had more than 5% failed requests.
set -euo pipefail

profile=${1:-full}
target=${TARGET:-http://frontend.hotel-res:5000}
script=/loadgen/mixed-workload.lua
threads=${THREADS:-4}
conns=${CONNECTIONS:-64}

# phase name | seconds | requests/s (0 = no load) | share of logins + reservations
case "$profile" in
  full) phases=(
    "warmup|30|200|0.01"
    "idle|60|0|0"
    "rate=50|90|50|0.01"
    "rate=100|90|100|0.01"
    "rate=250|90|250|0.01"
    "rate=500|90|500|0.01"
    "rate=1000|90|1000|0.01"
    "rate=1500|90|1500|0.01"
    "rate=2500|90|2500|0.01"
    "rate=500 writes=20|90|500|0.2"
    "idle|60|0|0") ;;
  smoke) phases=(
    "warmup|5|50|0.01"
    "idle|5|0|0"
    "rate=50|10|50|0.01"
    "rate=200 writes=20|10|200|0.2"
    "idle|5|0|0") ;;
  *) echo "unknown profile $profile (full or smoke)" >&2; exit 2 ;;
esac

utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# The frontend answers only after every service registered in consul, and
# searches need the databases seeded. Wait for one search and one
# recommendation to succeed.
probe="$target/hotels?inDate=2015-04-09&outDate=2015-04-10&lat=38.0235&lon=-122.095"
for i in $(seq 1 120); do
  if curl -fsS -o /dev/null "$probe" && curl -fsS -o /dev/null "$target/recommendations?require=rate&lat=38.0235&lon=-122.095"; then
    echo "app ready after ${i} probe(s)"
    break
  fi
  (( i == 120 )) && { echo "app not ready after 10 minutes" >&2; exit 1; }
  sleep 5
done

for p in "${phases[@]}"; do
  IFS='|' read -r name seconds rate writes <<<"$p"
  echo "$(utc) $name start"
  if (( rate == 0 )); then
    sleep "$seconds"
    continue
  fi
  out=$(WRITE_RATIO=$writes wrk -D exp -t "$threads" -c "$conns" -d "${seconds}s" -R "$rate" -s "$script" "$target" 2>&1) || {
    echo "$out"; echo "wrk failed in phase $name" >&2; exit 1; }
  total=$(awk '/requests in/ {print $1}' <<<"$out")
  achieved=$(awk '/^Requests\/sec:/ {print $2}' <<<"$out")
  errors=$(awk '/Non-2xx or 3xx responses:/ {print $NF}' <<<"$out")
  sockerr=$(awk -F'[ ,]+' '/Socket errors:/ {print $4+$6+$8+$10}' <<<"$out")
  latency=$(awk '/^ +Latency +[0-9]/ {print $2" mean, "$3" stdev, "$4" max"}' <<<"$out")
  printf '{"phase": "%s", "seconds": %s, "target_rps": %s, "write_ratio": %s, "requests": %s, "achieved_rps": %s, "non_2xx": %s, "socket_errors": %s, "latency": "%s"}\n' \
    "$name" "$seconds" "$rate" "$writes" "${total:-0}" "${achieved:-0}" "${errors:-0}" "${sockerr:-0}" "$latency"
  if (( ${errors:-0} + ${sockerr:-0} > ${total:-0} / 20 )); then
    # Keep going: the power data stays valid, but mark the phase for review.
    echo "$out"; echo "WARNING: more than 5% failed requests in phase $name"; failed=1
  fi
done
echo "$(utc) done"
exit "${failed:-0}"
