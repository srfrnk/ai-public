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
    && rm -rf /var/lib/apt/lists/*

# 2. Install Node.js LTS (v24) & npm
RUN curl -fsSL https://deb.nodesource.com/setup_24.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Hermes comes from the base image (package root: /opt/hermes); do NOT
# `pip install hermes-agent` here — that shadow copy is an unsanctioned
# 'pip' install and re-introduces the deprecation banner.
RUN npm install -g @earendil-works/pi-coding-agent

# 4. Copy pre-built standalone binaries for goose and crush
COPY ./bin-cache/goose /usr/local/bin/goose
COPY ./bin-cache/crush /usr/local/bin/crush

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
