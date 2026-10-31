#!/usr/bin/env bash
# Start the rootful container engines of the devcontainer: containerd (shared by
# Docker and nerdctl), dockerd and buildkitd (nerdctl build). Runs as root at every
# container start (postStartCommand, via sudo); the container has no systemd.
# Rootless Podman needs none of this. Idempotent: a running daemon is left alone.
# Logs: /var/log/beads-orch-engines/<daemon>.log.
set -u

if [ "$(id -u)" -ne 0 ]; then
  echo "engines-start: run as root (sudo beads-orch-engines-start)" >&2
  exit 1
fi

logs=/var/log/beads-orch-engines
mkdir -p "$logs" /run/containerd /run/buildkit

# cgroup v2 nesting, as in Docker's dind entrypoint: a cgroup with processes may
# not enable controllers for children, so move every process into a leaf first.
if [ -f /sys/fs/cgroup/cgroup.controllers ] && [ ! -d /sys/fs/cgroup/init ]; then
  if mkdir /sys/fs/cgroup/init 2>/dev/null; then
    while read -r pid; do
      { echo "$pid" > /sys/fs/cgroup/init/cgroup.procs; } 2>/dev/null || true
    done < /sys/fs/cgroup/cgroup.procs
    { sed -e 's/ / +/g' -e 's/^/+/' < /sys/fs/cgroup/cgroup.controllers \
        > /sys/fs/cgroup/cgroup.subtree_control; } 2>/dev/null \
      || echo "engines-start: could not enable cgroup controllers" >&2
  else
    echo "engines-start: /sys/fs/cgroup is read-only (not --privileged?); rootful containers may fail" >&2
  fi
fi

# Wait until a socket answers, at most 30 s.
wait_for() {
  local name=$1 sock=$2 i
  for i in $(seq 1 60); do
    [ -S "$sock" ] && return 0
    sleep 0.5
  done
  echo "engines-start: $name did not start; see $logs/$name.log" >&2
  return 1
}

start() {
  local name=$1 sock=$2
  shift 2
  if pgrep -x "$name" >/dev/null; then
    return 0
  fi
  rm -f "$sock"
  nohup "$@" >>"$logs/$name.log" 2>&1 </dev/null &
  wait_for "$name" "$sock"
}

start containerd /run/containerd/containerd.sock containerd
start dockerd /var/run/docker.sock \
  dockerd --containerd=/run/containerd/containerd.sock --group docker
start buildkitd /run/buildkit/buildkitd.sock \
  buildkitd --oci-worker=false --containerd-worker=true \
  --containerd-worker-addr=/run/containerd/containerd.sock
