#!/usr/bin/env bash
# Build the Hotel Reservation images and copy the third-party ones into the
# lab registry, so the SUT never pulls from Docker Hub during a booking.
#
#   bash workloads/hotel-reservation/images.sh            # build and tag only
#   bash workloads/hotel-reservation/images.sh --push     # also push
#
# Run --push from a lab host with Docker that reaches registry.lab (cp-01).
# REGISTRY overrides the target, e.g. for a local test cluster. Tags match
# app.yaml and ../hotel-reservation.yaml; change both when bumping one.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
registry=${REGISTRY:-registry.lab:5010/prac-sus}
push=0
[[ ${1:-} == --push ]] && push=1

images=()
build() {  # <tag> <context>
  docker build --platform linux/amd64 -t "$registry/$1" "$2"
  images+=("$registry/$1")
}
mirror() {  # <upstream> <tag>
  # A one-line build gives a single-platform amd64 image. A plain pull and
  # tag keeps the upstream multi-platform index, whose other platforms are
  # missing locally, so the push fails with "content digest not found".
  echo "FROM $1" | docker build --platform linux/amd64 -t "$registry/$2" -
  images+=("$registry/$2")
}

build hotel-reservation:6ecb097 "$here"
build hotel-loadgen:6ecb097-v1 "$here/loadgen"
mirror mongo:5.0.31 mongo:5.0.31
mirror memcached:1.6.38 memcached:1.6.38
mirror hashicorp/consul:1.13.2 consul:1.13.2
mirror jaegertracing/all-in-one:1.57.0 jaeger-all-in-one:1.57.0

if (( push )); then
  for i in "${images[@]}"; do docker push "$i"; done
  echo "pushed ${#images[@]} images to $registry"
else
  printf '%s\n' "${images[@]}"
  echo "built and tagged ${#images[@]} images; add --push to upload them"
fi
