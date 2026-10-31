# Development image for beads-orch. Dev tooling only: nothing here is a
# runtime dependency of the beads_orch package (ADR-0004).
# Python 3.11: the oldest version beads-orch supports. "3-" is the image's
# current major version; older majors no longer get updates.
FROM mcr.microsoft.com/devcontainers/python:3-3.11-trixie

# tmux keeps a long-running `orch run` alive and reattachable when the VS Code
# window that started it closes.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tmux \
    && rm -rf /var/lib/apt/lists/*

# Rootless Podman as the container engine (beads-orch-djv0): pasta for the
# network, uidmap for the user namespace, podman-compose for service stacks.
# No fuse-overlayfs: Podman would prefer it, but the storage volume supports
# the kernel's overlay, and this container has no /dev/fuse. newuidmap and
# newgidmap get file capabilities instead of setuid root: root here lacks
# CAP_SYS_ADMIN, so only vscode (the owner of the new user namespace) may
# write its id map (as in the quay.io/podman/stable image). The packages
# create a machine id; drop it: this container has none (docs/development.md),
# and orch's host id would otherwise switch to it.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
         podman crun passt uidmap netavark aardvark-dns podman-compose libcap2-bin \
    && rm -rf /var/lib/apt/lists/* \
    && chmod 0755 /usr/bin/newuidmap /usr/bin/newgidmap \
    && setcap cap_setuid+ep /usr/bin/newuidmap \
    && setcap cap_setgid+ep /usr/bin/newgidmap \
    && rm -f /etc/machine-id /var/lib/dbus/machine-id

# Rootful engines next to rootless Podman, so orch's container support can be
# tested against real Docker, nerdctl and Podman (as root, via sudo). They need
# the container to run --privileged (devcontainer.json); on a rootless host
# engine that is the host user's rights, not host root. Debian's Docker with
# compose and buildx; containerd is shared by dockerd and nerdctl. nftables:
# netavark (rootful Podman) runs nft.
# beads-orch-engines-start (postStartCommand) starts the daemons. vscode, and
# with it every agent, is in the group docker; it can sudo anyway.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
         docker.io docker-cli docker-compose docker-buildx containerd runc \
         containernetworking-plugins iptables nftables \
    && rm -rf /var/lib/apt/lists/* \
    && usermod -aG docker vscode \
    && rm -f /etc/machine-id /var/lib/dbus/machine-id

# nerdctl (with nerdctl compose) and BuildKit (for nerdctl build) are not in
# Debian. Bump each version and its checksums together (the release's
# SHA256SUMS for nerdctl, the release assets' digests for BuildKit).
ARG NERDCTL_VERSION=2.4.1
ARG NERDCTL_SHA256_AMD64=f6bbf02fd8a299cbcbc71a0bad113c1b63b3f33689bbb7d51b0fa98c6d361d5e
ARG NERDCTL_SHA256_ARM64=2b60e7311589342abec39ffd2c172bef51da31ccc1278a89ec3aa04d1d3040bb
ARG BUILDKIT_VERSION=0.34.0
ARG BUILDKIT_SHA256_AMD64=14813b1fb2a40082114e6d386c6fc5e7dd5298176ce7ee1a18bc33e73e109ac3
ARG BUILDKIT_SHA256_ARM64=0619ca3e3205a32ea2beb115e0242136e4a0716cc1917ba0ceaa4ef4d52382c9
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
      amd64) nsha="$NERDCTL_SHA256_AMD64"; bsha="$BUILDKIT_SHA256_AMD64" ;; \
      arm64) nsha="$NERDCTL_SHA256_ARM64"; bsha="$BUILDKIT_SHA256_ARM64" ;; \
      *) echo "unsupported architecture: $arch" >&2; exit 1 ;; \
    esac; \
    n="nerdctl-${NERDCTL_VERSION}-linux-${arch}.tar.gz"; \
    curl -fsSLo "/tmp/$n" \
      "https://github.com/containerd/nerdctl/releases/download/v${NERDCTL_VERSION}/$n"; \
    echo "$nsha  /tmp/$n" | sha256sum -c -; \
    tar -xzf "/tmp/$n" -C /usr/local/bin nerdctl; \
    b="buildkit-v${BUILDKIT_VERSION}.linux-${arch}.tar.gz"; \
    curl -fsSLo "/tmp/$b" \
      "https://github.com/moby/buildkit/releases/download/v${BUILDKIT_VERSION}/$b"; \
    echo "$bsha  /tmp/$b" | sha256sum -c -; \
    tar -xzf "/tmp/$b" -C /usr/local --strip-components=0 bin/buildctl bin/buildkitd; \
    rm "/tmp/$n" "/tmp/$b"; \
    nerdctl --version; buildkitd --version
COPY nerdctl.toml /etc/nerdctl/nerdctl.toml
COPY --chmod=755 engines-start.sh /usr/local/bin/beads-orch-engines-start

# Real Beads CLI, for working with this repo's own tickets. The tests never
# use it; they use the fakes in tests/fakes/. Bump version and checksums
# together (checksums.txt of the GitHub release).
ARG BD_VERSION=1.3.1
ARG BD_SHA256_AMD64=3219443a9734b89b93fb16ee8d65844759fa1b3cd3cf139c606b7353cfb0715c
ARG BD_SHA256_ARM64=c3b32c71a6c0cd6358a12c28272b17e6818db991da192f87df52339c222e423a

RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
      amd64) sha="$BD_SHA256_AMD64" ;; \
      arm64) sha="$BD_SHA256_ARM64" ;; \
      *) echo "unsupported architecture: $arch" >&2; exit 1 ;; \
    esac; \
    tarball="beads_${BD_VERSION}_linux_${arch}.tar.gz"; \
    curl -fsSLo "/tmp/$tarball" \
      "https://github.com/gastownhall/beads/releases/download/v${BD_VERSION}/$tarball"; \
    echo "$sha  /tmp/$tarball" | sha256sum -c -; \
    tar -xzf "/tmp/$tarball" -C /usr/local/bin bd; \
    rm "/tmp/$tarball"; \
    bd version

# Mount points of the named volumes in devcontainer.json. A fresh named volume
# copies the ownership of the directory it is mounted on, so creating them here
# makes the volumes writable for vscode instead of root.
RUN install -d -o vscode -g vscode \
      /workspaces /workspaces/beads-orch \
      /home/vscode/.claude \
      /home/vscode/.codex \
      /home/vscode/.config /home/vscode/.config/opencode /home/vscode/.config/gh \
      /home/vscode/.config/git \
      /home/vscode/.local /home/vscode/.local/share /home/vscode/.local/share/opencode \
      /home/vscode/.local/share/containers
# Mount point of beads-orch-config; it holds secrets.env, so only vscode may read it.
RUN install -d -m 700 -o vscode -g vscode /home/vscode/.config/orch

# zsh (with oh-my-zsh from the base image) is vscode's login shell, so tmux and
# new terminals start it; orch's gates keep their own `bash -lc` (gate_shell).
# orch's completion is sourced after oh-my-zsh's compinit, at the end of ~/.zshrc.
COPY orch-completion.zsh /etc/zsh/orch-completion.zsh
RUN chsh -s /usr/bin/zsh vscode \
    && echo 'source /etc/zsh/orch-completion.zsh' >> /home/vscode/.zshrc

# Lives in the image because the workspace volume is still empty when it runs.
COPY --chmod=755 post-create.sh /usr/local/bin/beads-orch-post-create
