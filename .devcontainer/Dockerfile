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
