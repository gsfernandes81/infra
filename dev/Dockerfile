# syntax=docker/dockerfile:1
FROM rust:1.99.1-slim-trixie@sha256:f6c4a35d21dbb3c89d7a8d056c193e94fc09037f2b58dd858b09c39a47dd02d7 AS rust
RUN rustup component add rustfmt clippy rust-analyzer \
    && rustup target add aarch64-unknown-linux-musl x86_64-unknown-linux-musl \
    && cargo install --jobs 2 --locked cargo-mutants@27.1.0 \
    && rm -rf /usr/local/cargo/registry

FROM python:3.13-slim-trixie@sha256:bf44cdfcb76cd3b41e879bc058fc37ec5872002ccfde7fcb765e218cde0cd79c

RUN apt-get update && apt-get install -y --no-install-recommends \
        git make screen fish openssh-client openssh-server procps \
        curl gnupg openssl ca-certificates tzdata less iproute2 \
        build-essential clang llvm pkg-config libssl-dev musl-tools \
        libjemalloc2 libgl1 libgomp1 postgresql-client mariadb-client fonts-liberation \
    && rm -rf /var/lib/apt/lists/* \
    && if ! grep -qx /usr/bin/fish /etc/shells; then echo /usr/bin/fish >> /etc/shells; fi

# Keep the JS toolchain and language servers available to all projects.
COPY --from=node:22-trixie-slim@sha256:45721e27b64d8e502e2f73c1662ecc4ec1e21da6c750402cbff7b508b4e42298 /usr/local/ /usr/local/
COPY --from=oven/bun:1.4.4@sha256:1d22548f177f4ff38e0c15baa3c2c46c6c2060ba2d1bc573bb4720b407548f1d /usr/local/bin/bun /usr/local/bin/bun
RUN ln -s bun /usr/local/bin/bunx && bun --version \
    && npm install -g typescript@5.9.3 typescript-language-server@6.0.2 \
        bash-language-server@5.8.1 yaml-language-server@1.25.0 \
        @microsoft/compose-language-service@1.0.0 vscode-langservers-extracted@4.10.0 \
        dockerfile-language-server-nodejs@0.15.0 fish-lsp@1.1.5 \
    && npm cache clean --force

ARG GH_VERSION=2.96.0
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
      arm64|amd64) : ;; \
      *) echo "unsupported arch: $arch" >&2; exit 1 ;; \
    esac; \
    curl -fsSL "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_${arch}.tar.gz" \
      | tar -xz -C /usr/local/bin --strip-components=2 "gh_${GH_VERSION}_linux_${arch}/bin/gh"; \
    /usr/local/bin/gh --version; \
    mv /usr/local/bin/gh /usr/local/bin/gh-real

ARG GLAB_VERSION=1.141.0
ARG GLAB_SHA256_arm64=0ecd71faac5a744fbf0abd35224d2bda3a008f6211effd7190020c1f461d0e5e
ARG GLAB_SHA256_amd64=0147da1669cc0833533cc31d444294a9cac14577637eb181a327383c7a063893
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
      arm64) sha="${GLAB_SHA256_arm64}" ;; \
      amd64) sha="${GLAB_SHA256_amd64}" ;; \
      *) echo "unsupported arch: $arch" >&2; exit 1 ;; \
    esac; \
    curl -fsSLo /tmp/glab.tgz \
      "https://gitlab.com/api/v4/projects/gitlab-org%2Fcli/packages/generic/glab/${GLAB_VERSION}/glab_${GLAB_VERSION}_linux_${arch}.tar.gz"; \
    echo "${sha}  /tmp/glab.tgz" | sha256sum -c -; \
    tar -xzf /tmp/glab.tgz -C /usr/local/bin --strip-components=1 bin/glab; \
    rm /tmp/glab.tgz; \
    glab --version

RUN --mount=type=bind,source=install-gitleaks,target=/tmp/install-gitleaks \
    bash /tmp/install-gitleaks /usr/local/bin

RUN apt-get update && apt-get install -y --no-install-recommends \
        ripgrep fd-find jq tree file unzip zip xz-utils rsync sqlite3 \
        shellcheck shfmt bat fzf git-delta htop lsof strace bind9-dnsutils \
        netcat-openbsd wget patch bc psmisc \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/bin/fdfind /usr/local/bin/fd \
    && ln -sf /usr/bin/batcat /usr/local/bin/bat

ARG HELIX_VERSION=25.07.1
ARG HELIX_SHA256_arm64=ce23fa8d395e633e3e54c052012f11965d91d8d5c2bfa659685f50430b4f8175
ARG HELIX_SHA256_amd64=3f08e63ecd388fff657ad39722f88bb03dcf326f1f2da2700d99e1dc40ab2e8b
RUN set -eux; \
    case "$(dpkg --print-architecture)" in \
      arm64) a=aarch64; sha="${HELIX_SHA256_arm64}" ;; \
      amd64) a=x86_64;  sha="${HELIX_SHA256_amd64}" ;; \
      *) echo "unsupported arch" >&2; exit 1 ;; \
    esac; \
    curl -fsSLo /tmp/hx.tar.xz "https://github.com/helix-editor/helix/releases/download/${HELIX_VERSION}/helix-${HELIX_VERSION}-${a}-linux.tar.xz"; \
    echo "${sha}  /tmp/hx.tar.xz" | sha256sum -c -; \
    mkdir -p /opt/helix; tar -xJf /tmp/hx.tar.xz -C /opt/helix --strip-components=1; rm /tmp/hx.tar.xz; \
    ln -sf /opt/helix/hx /usr/local/bin/hx; \
    HELIX_RUNTIME=/opt/helix/runtime hx --version
ENV HELIX_RUNTIME=/opt/helix/runtime \
    EDITOR=hx \
    VISUAL=hx

ARG TAPLO_VERSION=0.10.0
ARG TAPLO_SHA256_arm64=033681d01eec8376c3fd38fa3703c79316f5e14bb013d859943b60a07bccdcc3
ARG TAPLO_SHA256_amd64=8fe196b894ccf9072f98d4e1013a180306e17d244830b03986ee5e8eabeb6156
ARG YQ_VERSION=v4.54.1
ARG YQ_SHA256_arm64=189088da0c6429ec5178dfaab1a114805f6cab0b61b165ab236efedf1d57a71b
ARG YQ_SHA256_amd64=8e34fc298390875de416e6a4afcb8cabeceb25d9aa8506c1a2f9353cf702ea5f
RUN set -eux; \
    case "$(dpkg --print-architecture)" in \
      arm64) t=aarch64; y=arm64; \
             ts="${TAPLO_SHA256_arm64}"; ys="${YQ_SHA256_arm64}" ;; \
      amd64) t=x86_64;  y=amd64; \
             ts="${TAPLO_SHA256_amd64}"; ys="${YQ_SHA256_amd64}" ;; \
      *) echo "unsupported arch" >&2; exit 1 ;; \
    esac; \
    gh_rel=https://github.com; \
    curl -fsSLo /tmp/taplo.gz "$gh_rel/tamasfe/taplo/releases/download/${TAPLO_VERSION}/taplo-linux-$t.gz"; \
    echo "$ts  /tmp/taplo.gz" | sha256sum -c -; gunzip -c /tmp/taplo.gz > /usr/local/bin/taplo; rm /tmp/taplo.gz; \
    curl -fsSLo /usr/local/bin/yq "$gh_rel/mikefarah/yq/releases/download/${YQ_VERSION}/yq_linux_$y"; \
    echo "$ys  /usr/local/bin/yq" | sha256sum -c -; \
    chmod 0755 /usr/local/bin/taplo /usr/local/bin/yq; \
    taplo --version; yq --version

COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /uvx /bin/
ARG RUFF_VERSION=0.17.0
ARG TY_VERSION=0.0.87
RUN UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin UV_PYTHON_DOWNLOADS=0 \
        uv tool install "ruff==${RUFF_VERSION}" \
    && UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin UV_PYTHON_DOWNLOADS=0 \
        uv tool install "ty==${TY_VERSION}" \
    && rm -rf /root/.cache/uv \
    && ruff --version && ty --version

ARG ANSIBLE_CORE_VERSION=2.21.3
RUN pip install --no-cache-dir "ansible-core==${ANSIBLE_CORE_VERSION}" \
    && ansible --version

# Use the official PyPI bundle so image builds do not depend on Galaxy.
# Keep only the collections in ansible/requirements.yml and their shared dependency.
ARG ANSIBLE_BUNDLE_VERSION=14.3.1
ARG ANSIBLE_BUNDLE_SHA256=efa64b9aa99549d5ad35fa4dadedc258371138db5dc174f47dc026630eda90c9
RUN --mount=type=tmpfs,target=/tmp/bundle set -eu; \
    echo "ansible==${ANSIBLE_BUNDLE_VERSION} --hash=sha256:${ANSIBLE_BUNDLE_SHA256}" | \
        pip install --no-cache-dir --no-deps --no-compile --only-binary=:all: \
        --require-hashes --target /tmp/bundle -r /dev/stdin; \
    dest=/usr/share/ansible/collections/ansible_collections; \
    for collection in ansible/posix community/general community/docker community/library_inventory_filtering_v1; do \
        mkdir -p "$dest/${collection%/*}"; \
        cp -a "/tmp/bundle/ansible_collections/$collection" "$dest/$collection"; \
    done; \
    ansible-galaxy collection list

# Only the client and Compose for offline config checks. No daemon or host socket.
ARG DOCKER_VERSION=29.9.2
ARG DOCKER_SHA256_arm64=873b3e0207857c3b2f28392fb922f3ea6efe37620c16d4d4aaf2fef409c90b73
ARG DOCKER_SHA256_amd64=9ac225999fd5e863f7694c728ef23d480616b1e5639328fa309befd4243d69eb
ARG COMPOSE_VERSION=5.6.1
ARG COMPOSE_SHA256_arm64=42cfa75f51ad0ccf290bad37899e0038a8c10a0069e85233ecc1d53e3ff1347d
ARG COMPOSE_SHA256_amd64=47737f4236e6d3ccea7291995203f8f018058783b4c3a9469119811a0b5db8c0
RUN set -eux; \
    case "$(dpkg --print-architecture)" in \
      arm64) triple=aarch64; dsha="${DOCKER_SHA256_arm64}"; csha="${COMPOSE_SHA256_arm64}" ;; \
      amd64) triple=x86_64;  dsha="${DOCKER_SHA256_amd64}"; csha="${COMPOSE_SHA256_amd64}" ;; \
      *) echo "unsupported arch" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /tmp/docker.tgz "https://download.docker.com/linux/static/stable/${triple}/docker-${DOCKER_VERSION}.tgz"; \
    echo "${dsha}  /tmp/docker.tgz" | sha256sum -c -; \
    tar -xzf /tmp/docker.tgz -C /usr/local/bin --strip-components=1 docker/docker; \
    rm /tmp/docker.tgz; \
    mkdir -p /usr/local/lib/docker/cli-plugins; \
    curl -fsSL -o /usr/local/lib/docker/cli-plugins/docker-compose \
      "https://github.com/docker/compose/releases/download/v${COMPOSE_VERSION}/docker-compose-linux-${triple}"; \
    echo "${csha}  /usr/local/lib/docker/cli-plugins/docker-compose" | sha256sum -c -; \
    chmod 0755 /usr/local/lib/docker/cli-plugins/docker-compose; \
    docker --version; \
    docker compose version
ENV DOCKER_HOST=unix:///nonexistent-no-daemon-here.sock

# The build uses only public toolchains. Project sources and logins stay on volumes.
COPY --from=rust /usr/local/rustup /usr/local/rustup
COPY --from=rust /usr/local/cargo/bin/ /usr/local/bin/
ENV RUSTUP_HOME=/usr/local/rustup \
    UV_PYTHON_INSTALL_DIR=/opt/uv-python UV_LINK_MODE=copy \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
RUN uv python install 3.12 --no-bin \
    && pip install --no-cache-dir rust-just==1.59.0 playwright==1.62.0 \
    && playwright install --with-deps chromium-headless-shell \
    && chmod -R a+rX /opt/playwright /opt/uv-python \
    && rm -rf /var/lib/apt/lists/* /root/.cache/uv

ARG OPENCODE_VERSION=2.6.1
RUN set -eu; \
    case "$(dpkg --print-architecture)" in \
      arm64) arch=arm64; sha=cbd33246b6e4766fc9f0fc6eae5617fbe9dc926aac841d6e6c1090ad4f8925b1 ;; \
      amd64) arch=x64; sha=90802c57ae6c1aab322744314812c9ca4c9aee5ea994d3f79d55d48036e5ea02 ;; \
    esac; \
    curl -fsSLo /tmp/oc.tgz "https://github.com/anomalyco/opencode/releases/download/v${OPENCODE_VERSION}/opencode-linux-${arch}.tar.gz"; \
    echo "$sha  /tmp/oc.tgz" | sha256sum -c -; \
    tar -xzf /tmp/oc.tgz -C /usr/local/bin; rm /tmp/oc.tgz; \
    test "$(opencode --version)" = "opencode v${OPENCODE_VERSION}"

# Claude Code updates itself in place, like OpenCode: its npm prefix is owned
# by dev and outside the mounted home directories, so claude update and the
# background updater need neither root nor a container recreate.
ARG CLAUDE_CODE_VERSION=2.1.354
RUN set -eu; \
    npm install -g --prefix /opt/npm-global "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}"; \
    npm cache clean --force; \
    test "$(HOME=/tmp CLAUDE_CONFIG_DIR=/tmp/claude-build-check /opt/npm-global/bin/claude --version | cut -d' ' -f1)" = "${CLAUDE_CODE_VERSION}"; \
    rm -rf /tmp/claude-build-check; \
    chown -R 1001:1001 /opt/npm-global

RUN groupadd -g 1001 dev && useradd -m -u 1001 -g dev -s /usr/bin/fish dev \
    && install -d -o dev -g dev /home/dev/src /home/dev/.opencode /home/dev/.opencode/bin \
    && mv /usr/local/bin/opencode /home/dev/.opencode/bin/ \
    && chown dev:dev /home/dev/.opencode/bin/opencode
ENV PATH="/home/dev/.opencode/bin:/opt/npm-global/bin:${PATH}" \
    NPM_CONFIG_PREFIX=/opt/npm-global \
    CLAUDE_CONFIG_DIR=/home/dev/.config/claude
COPY sshd_config ssh_config /etc/dev/
COPY --chmod=755 entrypoint.sh dev-health dev-setup gh /usr/local/bin/
COPY github_token.py /usr/local/bin/
USER dev
WORKDIR /home/dev/src
# /home/dev/src is seeded above, so an empty src volume inherits dev's ownership.
# An empty zed-binary-download volume inherits ownership of ~/.zed_server here.
RUN mkdir -p ~/.config ~/.local/share ~/.local/state ~/.github-token ~/.hub ~/.ssh-host ~/.ssh/cp ~/.env.d/dd ~/.env.d/or3 ~/.zed_server \
    && chmod 700 ~/.ssh ~/.hub ~/.ssh-host ~/.env.d \
    && test -w "$(dirname "$(command -v claude)")" \
    && test -w /opt/npm-global/lib/node_modules \
    && cargo mutants --version && rustc --version && just --version \
    && CLAUDE_CONFIG_DIR=/tmp/claude-build-check claude --version \
    && rm -rf /tmp/claude-build-check
CMD ["entrypoint.sh"]
