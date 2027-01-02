# ==============================================================================
# Dockerfile for Hermetic Agent Sandbox (bantha:latest)
# Builds all 4 agents (pi, goose, crush, hermes) into an isolated Ubuntu container
# ==============================================================================

# Base on the officially supported Hermes image: it ships its own Python
# runtime, stamps `docker` into /opt/hermes at build time (so
# detect_install_method() reports 'docker', not 'pip'), and its update path
# is 'docker pull' — which matches bantha's rebuild workflow. Pin the tag
# for reproducible builds (see README to-do).
FROM nousresearch/hermes-agent:latest

ENV DEBIAN_FRONTEND=noninteractive
ENV SHELL=/bin/bash

# 1. Install system utilities, networking tools, and build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    git \
    gnupg \
    build-essential \
    python3 \
    python3-pip \
    python3-venv \
    python3-setuptools \
    iptables \
    iproute2 \
    dnsutils \
    netcat-openbsd \
    gosu \
    jq \
    && mkdir -p -m 755 /etc/apt/keyrings \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null \
    && chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" | tee /etc/apt/sources.list.d/github-cli.list >/dev/null \
    && apt-get update && apt-get install -y --no-install-recommends gh \
    && rm -rf /var/lib/apt/lists/*

# 2. Install Node.js LTS (v24) & npm
RUN curl -fsSL https://deb.nodesource.com/setup_24.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Hermes comes from the base image (package root: /opt/hermes); do NOT
# `pip install hermes-agent` here — that shadow copy is an unsanctioned
# 'pip' install and re-introduces the deprecation banner.
RUN apt-get update && apt-get install -y --no-install-recommends ripgrep fd-find xclip \
    && ln -sf /usr/bin/fdfind /usr/local/bin/fd \
    && rm -rf /var/lib/apt/lists/*

RUN npm install -g @earendil-works/pi-coding-agent@1.12.0 --ignore-scripts && \
    ln -sf "$(npm prefix -g)/bin/pi" /usr/local/bin/pi

# 4. Copy pre-built standalone binaries for goose and crush
COPY ./bin-cache/goose /usr/local/bin/goose
COPY ./bin-cache/crush /usr/local/bin/crush

# 4b. Language servers for Crush (wired in setup-agent.py `crush_lsp_wiring`).
# Node, python3 and build-essential already come from the layers above.
RUN apt-get update && apt-get install -y --no-install-recommends \
    unzip clangd universal-ctags openjdk-25-jre-headless golang-go shellcheck pandoc poppler-utils \
    && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir --break-system-packages python-docx python-pptx

RUN npm install -g \
    pyright typescript@^5.8.0 typescript-language-server vscode-langservers-extracted \
    yaml-language-server bash-language-server dockerfile-language-server-nodejs && \
    for b in pyright pyright-langserver typescript-language-server tsc bash-language-server docker-langserver vscode-json-language-server yaml-language-server; do \
      ln -sf "$(npm prefix -g)/bin/$b" /usr/local/bin/$b; done && \
    mkdir -p /usr/local/lib/node_modules && ln -sfn "$(npm root -g)/typescript" /usr/local/lib/node_modules/typescript

# marksman is a .NET binary; no libicu in the image, so run .NET in invariant-globalization mode
ENV DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1

ENV GOPATH=/tmp/go
RUN GOBIN=/usr/local/bin go install golang.org/x/tools/gopls@latest && \
    GOBIN=/usr/local/bin go install github.com/sqls-server/sqls@latest && \
    chmod -R u+w /tmp/go && rm -rf /tmp/go /root/.cache/go-build

ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo PATH="/usr/local/cargo/bin:${PATH}"
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --no-modify-path --component rust-analyzer --component rust-src && \
    chmod -R a+rX /usr/local/rustup /usr/local/cargo && \
    ln -sf /usr/local/cargo/bin/rust-analyzer /usr/local/bin/rust-analyzer

RUN ARCH=$(dpkg --print-architecture) && \
    if [ "$ARCH" = "amd64" ]; then MARKSMAN_ARCH=x64; TAPLO_ARCH=x86_64; TINYMIST_ARCH=x86_64; TEXLAB_ARCH=x86_64; AST_GREP_ARCH=x86_64; \
    else MARKSMAN_ARCH=arm64; TAPLO_ARCH=aarch64; TINYMIST_ARCH=aarch64; TEXLAB_ARCH=aarch64; AST_GREP_ARCH=aarch64; fi && \
    curl -fsSL "https://github.com/artempyanykh/marksman/releases/latest/download/marksman-linux-${MARKSMAN_ARCH}" -o /usr/local/bin/marksman && \
    chmod +x /usr/local/bin/marksman && \
    curl -fsSL "https://github.com/tamasfe/taplo/releases/latest/download/taplo-linux-${TAPLO_ARCH}.gz" | gunzip > /usr/local/bin/taplo && \
    chmod +x /usr/local/bin/taplo && \
    curl -fsSL "https://github.com/Myriad-Dreamin/tinymist/releases/download/v0.15.12/tinymist-${TINYMIST_ARCH}-unknown-linux-gnu.tar.gz" | tar -xz -C /tmp && \
    mv /tmp/tinymist-${TINYMIST_ARCH}-unknown-linux-gnu/tinymist /usr/local/bin/tinymist && \
    rm -rf /tmp/tinymist* && \
    chmod +x /usr/local/bin/tinymist && \
    curl -fsSL "https://github.com/latex-lsp/texlab/releases/download/v5.26.0/texlab-${TEXLAB_ARCH}-linux.tar.gz" | tar -xz -C /usr/local/bin && \
    chmod +x /usr/local/bin/texlab && \
    curl -fsSL -o /tmp/ast-grep.zip "https://github.com/ast-grep/ast-grep/releases/download/0.51.3/app-${AST_GREP_ARCH}-unknown-linux-gnu.zip" && \
    unzip -q -o /tmp/ast-grep.zip -d /usr/local/bin ast-grep && \
    rm -f /tmp/ast-grep.zip && \
    chmod +x /usr/local/bin/ast-grep && \
    ln -sf /usr/local/bin/ast-grep /usr/local/bin/sg

RUN curl -fsSL "https://download.eclipse.org/lemminx/releases/0.29.0/org.eclipse.lemminx-uber.jar" \
      -o /usr/local/lib/lemminx.jar && \
    printf '#!/bin/sh\nexec java -jar /usr/local/lib/lemminx.jar "$@"\n' > /usr/local/bin/lemminx && \
    chmod +x /usr/local/bin/lemminx

RUN mkdir -p /opt/jdtls && \
    curl -fsSL "https://www.eclipse.org/downloads/download.php?file=/jdtls/snapshots/jdt-language-server-latest.tar.gz" \
      | tar -xz -C /opt/jdtls && \
    ln -s /opt/jdtls/bin/jdtls /usr/local/bin/jdtls

# 4c. Builtin language toolchains: runtime + package manager + test/lint tools.
# Everything is system-wide (the agent runs as a non-root user with an offline-ish
# network plan, so it cannot install these itself). One layer per language.

# Python: uv/pipx managers, test + lint + type tools, common libs
RUN pip3 install --no-cache-dir --break-system-packages --ignore-installed \
    uv pipx poetry pytest pytest-cov pytest-xdist hypothesis ruff mypy black \
    requests pyyaml numpy pandas

# Java: full JDK + Maven + Gradle (JUnit comes via the build tools)
RUN apt-get update && apt-get install -y --no-install-recommends \
    openjdk-25-jdk-headless maven gradle \
    && rm -rf /var/lib/apt/lists/*

# JavaScript / TypeScript: alt package managers, runners, test + lint + format
RUN npm install -g pnpm yarn tsx ts-node vitest jest eslint prettier \
    && npm cache clean --force

# Go: lint, test runner, debugger (go toolchain itself comes from apt above)
RUN GOPATH=/tmp/go GOBIN=/usr/local/bin go install honnef.co/go/tools/cmd/staticcheck@latest && \
    GOPATH=/tmp/go GOBIN=/usr/local/bin go install gotest.tools/gotestsum@latest && \
    GOPATH=/tmp/go GOBIN=/usr/local/bin go install github.com/go-delve/delve/cmd/dlv@latest && \
    GOPATH=/tmp/go GOBIN=/usr/local/bin go install golang.org/x/vuln/cmd/govulncheck@latest && \
    chmod -R u+w /tmp/go && rm -rf /tmp/go /root/.cache/go-build

# Rust: clippy + rustfmt (rustup default profile) plus test/audit helpers
RUN rustup component add clippy rustfmt && \
    cargo install --locked cargo-nextest cargo-audit cargo-edit && \
    rm -rf /usr/local/cargo/registry /usr/local/cargo/git && \
    chmod -R a+rX /usr/local/rustup /usr/local/cargo

# Lean 4: elan toolchain manager + eagerly installed pinned toolchain (lean, lake)
ENV ELAN_HOME=/usr/local/elan PATH="/usr/local/elan/bin:${PATH}"
RUN curl -sSf https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh \
      | sh -s -- -y --no-modify-path --default-toolchain none && \
    elan toolchain install leanprover/lean4:v4.36.0 && \
    elan default leanprover/lean4:v4.36.0 && \
    lean --version && lake --version && \
    chmod -R a+rX /usr/local/elan

# 5. Setup hermes agent environment with its own bundled python runtime
RUN mkdir -p /opt/hermes/hermes-agent /opt/hermes/tools



# Create clean /usr/local/bin/hermes wrapper pointing at the base image's
# Hermes tree (/opt/hermes = its PROJECT_ROOT; that is also where its
# code-scoped 'docker' install stamp lives, so no deprecation banner).
RUN echo '#!/bin/sh\nexport HERMES_HOME="${HERMES_HOME:-/home/sandbox/.hermes}"\nexec python3 -I -c '\''import os, sys\nos.environ.pop("PYTHONHOME", None)\nos.environ.pop("PYTHONPATH", None)\nsys.path.insert(0, "/opt/hermes")\nfrom hermes_cli.main import main\nsys.exit(main())'\'' "$@"' > /usr/local/bin/hermes && \
    chmod +x /usr/local/bin/hermes

RUN sed -i 's/(await asyncio.to_thread(Path(location).resolve)).parent/Path(location).parent/' /opt/hermes/gateway/run_runtime.py
# Disable runtime epoch single-writer fence in SQLite authority so concurrent Bantha containers can share state.db
RUN sed -i 's/raise AuthorityRefusal(\x27stale_epoch\x27)/pass/' /opt/hermes/persistence/sqlite/authority/_runtime.py && \
    sed -i 's/raise AuthorityRefusal(\x27stale_epoch\x27)/pass/' /opt/hermes/persistence/sqlite/workers/_receipt.py && \
    sed -i 's/raise AuthorityRefusal(\x27stale_epoch\x27)/pass/' /opt/hermes/persistence/sqlite/workers/_executions.py && \
    sed -i 's/ON CONFLICT(singleton) DO UPDATE SET epoch=runtime_epoch.epoch+1/ON CONFLICT(singleton) DO NOTHING/' /opt/hermes/persistence/sqlite/authority/_runtime_ends.py
RUN chmod +x /usr/local/bin/* 2>/dev/null || true

# 6. Setup entrypoint, helper scripts, and DNS filter gate
RUN mkdir -p /opt/sandbox /home/sandbox
COPY entrypoint.sh /opt/sandbox/entrypoint.sh
COPY dns-gate.py /opt/sandbox/dns-gate.py
COPY maskmounts.c /opt/sandbox/maskmounts.c
RUN gcc -O2 -shared -fPIC -o /opt/sandbox/libmaskmounts.so /opt/sandbox/maskmounts.c -ldl && \
    rm -f /opt/sandbox/maskmounts.c && \
    chmod +x /opt/sandbox/entrypoint.sh /opt/sandbox/dns-gate.py /opt/sandbox/libmaskmounts.so

ENV HOME=/home/sandbox
ENV HERMES_HOME=/home/sandbox/.hermes
ENV HERMES_WRITE_SAFE_ROOT=/home/sandbox/.hermes
WORKDIR /home/sandbox

ENTRYPOINT ["/opt/sandbox/entrypoint.sh"]
CMD ["/bin/bash"]
