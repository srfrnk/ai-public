#!/bin/bash
set -e

# ==============================================================================
# Agent Sandbox Container Entrypoint
# Applies Linux kernel netfilter (iptables) rules and starts the DNS filtering gate.
# Sets up non-root host user matching UID/GID, then executes target agent.
# ==============================================================================

# Parse configuration JSON passed via AGENT_NET_PLAN
NET_PLAN="${AGENT_NET_PLAN:-}"

if [ -n "$NET_PLAN" ] && [ "${BANTHA_INTERNAL_NET:-0}" != "1" ]; then
    # 1. Flush existing iptables
    iptables -F
    iptables -X
    iptables -t nat -F
    iptables -t nat -X

    # 2. Extract Mode
    MODE=$(python3 -c "import json, sys; d=json.loads(sys.argv[1]); print(d.get('mode', 'hermetic'))" "$NET_PLAN")

    if [ "$MODE" = "hermetic" ]; then
        # Default policy DROP ALL
        iptables -P INPUT DROP
        iptables -P FORWARD DROP
        iptables -P OUTPUT DROP

        # Loopback interface always allowed
        iptables -A INPUT -i lo -j ACCEPT
        iptables -A OUTPUT -o lo -j ACCEPT

        # Established and related traffic
        iptables -A INPUT -m state --state ESTABLISHED,RELATED -j ACCEPT
        iptables -A OUTPUT -m state --state ESTABLISHED,RELATED -j ACCEPT

        # 3. Block SNTP (UDP port 123)
        BLOCK_SNTP=$(python3 -c "import json, sys; d=json.loads(sys.argv[1]); print(d.get('sntp', {}).get('blockAll', True))" "$NET_PLAN")
        if [ "$BLOCK_SNTP" = "True" ]; then
            iptables -A OUTPUT -p udp --dport 123 -j DROP
        fi

        # 4. Explicitly block outbound DNS-over-HTTPS (DoH) / DNS-over-TLS (DoT) circumvention
        # Known public DoH/DoT resolver IPs (Cloudflare, Google, Quad9, OpenDNS)
        DOH_IPS="1.1.1.1 1.0.0.1 8.8.8.8 8.8.4.4 9.9.9.9 149.112.112.112 208.67.222.222 208.67.220.220"
        for doh_ip in $DOH_IPS; do
            iptables -A OUTPUT -p tcp -d "$doh_ip" --dport 443 -j DROP
            iptables -A OUTPUT -p tcp -d "$doh_ip" --dport 853 -j DROP
            iptables -A OUTPUT -p udp -d "$doh_ip" --dport 853 -j DROP
        done

        # 5. Start DNS filter gate & configure redirection
        DNS_ENABLED=$(python3 -c "import json, sys; d=json.loads(sys.argv[1]); print(d.get('dns', {}).get('enabled', True))" "$NET_PLAN")
        if [ "$DNS_ENABLED" = "True" ]; then
            DNS_GATE_UID=65534
            DNS_GATE_LOG=/tmp/dns-gate.log
            echo "[entrypoint] starting dns gate as uid $DNS_GATE_UID" >> "$DNS_GATE_LOG"
            /usr/sbin/gosu "$DNS_GATE_UID:$DNS_GATE_UID" python3 /opt/sandbox/dns-gate.py "$NET_PLAN" >> "$DNS_GATE_LOG" 2>&1 &
            DNS_PID=$!
            # A silent gate death here means every allowlisted lookup times out
            # (nothing listens on the gate port), so verify it actually came up.
            sleep 1
            if ! kill -0 "$DNS_PID" 2>/dev/null; then
                echo "[entrypoint] dns gate (pid $DNS_PID) exited early" >> "$DNS_GATE_LOG"
            fi

            # Redirect outbound UDP 53 to the DNS gate at the plan's gatePort.
            # Exclude only the gate's own UID so its upstream queries are not redirected back
            # to itself (nat OUTPUT sees every locally generated packet, gate included).
            DNS_GATE_PORT=$(python3 -c "import json, sys; d=json.loads(sys.argv[1]); print(d.get('dns', {}).get('gatePort', ''))" "$NET_PLAN")
            if [ -n "$DNS_GATE_PORT" ]; then
            iptables -t nat -A OUTPUT -p udp --dport 53 -m owner ! --uid-owner "$DNS_GATE_UID" -j REDIRECT --to-ports "$DNS_GATE_PORT"
            fi

            # Allow the DNS gate UID exclusively to make outbound UDP 53 to configured upstreams
            UPSTREAMS=$(python3 -c "import json, sys; d=json.loads(sys.argv[1]); print(' '.join(d.get('dns', {}).get('upstreamServers', [])))" "$NET_PLAN")
            for up in $UPSTREAMS; do
                iptables -A OUTPUT -p udp -d "$up" --dport 53 -m owner --uid-owner "$DNS_GATE_UID" -j ACCEPT
            done

            # Drop any direct plain UDP/TCP DNS queries from non-root or unredirected sockets
            BLOCK_OTHER_DNS=$(python3 -c "import json, sys; d=json.loads(sys.argv[1]); print(d.get('dns', {}).get('blockPlainUdpDns', True))" "$NET_PLAN")
            if [ "$BLOCK_OTHER_DNS" = "True" ]; then
                iptables -A OUTPUT -p udp --dport 53 -j DROP
                iptables -A OUTPUT -p tcp --dport 53 -j DROP
            fi
        fi

        # 6. Apply whitelisted Egress rules (TCP/UDP to IPs and ports)
        # Never default to 0.0.0.0/0 when domains are specified; resolve domains or require explicit IPs
        python3 -c "
import json, sys, subprocess, socket

plan = json.loads(sys.argv[1])
egress = plan.get('egressRules', [])

for rule in egress:
    proto = rule.get('proto', 'tcp')
    ips = set(rule.get('ips', []))
    ports = rule.get('ports', [])
    domains = rule.get('domains', [])

    # If domain names are configured, resolve them dynamically to host IPs
    for d in domains:
        clean_d = d.lstrip('*').lstrip('.')
        try:
            resolved = socket.gethostbyname_ex(clean_d)[2]
            for r_ip in resolved:
                ips.add(r_ip)
        except Exception:
            pass
    
    if ips and ports:
        for ip in ips:
            for port in ports:
                subprocess.run(['iptables', '-A', 'OUTPUT', '-p', proto, '-d', str(ip), '--dport', str(port), '-j', 'ACCEPT'], check=False)
    elif ips:
        for ip in ips:
            subprocess.run(['iptables', '-A', 'OUTPUT', '-p', proto, '-d', str(ip), '-j', 'ACCEPT'], check=False)
    elif ports and not domains:
        # Only permit general port egress if no domain restrictions were configured
        for port in ports:
            subprocess.run(['iptables', '-A', 'OUTPUT', '-p', proto, '--dport', str(port), '-j', 'ACCEPT'], check=False)
" "$NET_PLAN"

        # 6. Apply Ingress rules
        python3 -c "
import json, sys, subprocess

plan = json.loads(sys.argv[1])
ingress = plan.get('ingressRules', [])

for rule in ingress:
    proto = rule.get('proto', 'tcp')
    ips = rule.get('ips', [])
    ports = rule.get('ports', [])
    if ports:
        for port in ports:
            if ips:
                for ip in ips:
                    subprocess.run(['iptables', '-A', 'INPUT', '-p', proto, '-s', str(ip), '--dport', str(port), '-j', 'ACCEPT'], check=False)
            else:
                subprocess.run(['iptables', '-A', 'INPUT', '-p', proto, '--dport', str(port), '-j', 'ACCEPT'], check=False)
" "$NET_PLAN"
    fi
fi

# Ensure sandbox user exists with host UID/GID
HOST_UID="${HOST_UID:-1000}"
HOST_GID="${HOST_GID:-1000}"

# If ubuntu user exists with 1000, remove or reuse it to prevent HOME=/home/ubuntu
if id "ubuntu" >/dev/null 2>&1; then
    userdel -r ubuntu >/dev/null 2>&1 || true
fi

if ! getent group "$HOST_GID" >/dev/null 2>&1; then
    groupadd -g "$HOST_GID" sandbox 2>/dev/null || true
fi

if ! getent passwd "$HOST_UID" >/dev/null 2>&1; then
    useradd -u "$HOST_UID" -g "$HOST_GID" -m -d /home/sandbox -s /bin/bash sandbox 2>/dev/null || true
fi

export HOME=/home/sandbox
export USER=sandbox
export HERMES_HOME="${HERMES_HOME:-/home/sandbox/.hermes}"
export HERMES_WRITE_SAFE_ROOT="${HERMES_WRITE_SAFE_ROOT:-/home/sandbox/.hermes}"

# If /home/sandbox/.hermes-host is mounted, populate /home/sandbox/.hermes as a container-local
# directory symlinking persistent files and directories from .hermes-host.
# This prevents gateway.lock, gateway.sock, and runtime lock conflicts between concurrent containers
# while sharing state.db, sessions, memories, and configuration.
if [ -d /home/sandbox/.hermes-host ]; then
    mkdir -p /home/sandbox/.hermes
    for item in /home/sandbox/.hermes-host/* /home/sandbox/.hermes-host/.*; do
        base=$(basename "$item")
        if [ "$base" != "." ] && [ "$base" != ".." ] && [ "$base" != "*" ]; then
            if [ ! -e "/home/sandbox/.hermes/$base" ]; then
                ln -s "$item" "/home/sandbox/.hermes/$base" 2>/dev/null || true
            fi
        fi
    done
    rm -f /home/sandbox/.hermes/gateway* 2>/dev/null || true
    chmod 0700 /home/sandbox/.hermes 2>/dev/null || true
fi

# Fix ownership of container home directory if mounted or created
chown -R "$HOST_UID:$HOST_GID" /home/sandbox 2>/dev/null || true

# Setup Sandbox Awareness layer (Positive-Only disclosure)
mkdir -p /etc/sandbox-awareness /home/sandbox

# Unpack runtime awareness resources if provided
if [ -n "$AGENT_RESOURCES_PAYLOAD" ]; then
    python3 -c "
import base64, json, sys, os

try:
    raw = base64.b64decode(sys.argv[1]).decode('utf-8')
    payload = json.loads(raw)
    
    os.makedirs('/etc/sandbox-awareness', exist_ok=True)
    with open('/etc/sandbox-awareness/available-resources.json', 'w') as f:
        json.dump(payload.get('json', {}), f, indent=2)
        
    with open('/etc/sandbox-awareness/AVAILABLE_RESOURCES.md', 'w') as f:
        f.write(payload.get('markdown', ''))
except Exception as e:
    pass
" "$AGENT_RESOURCES_PAYLOAD"
fi

# Ensure AGENTS.md exists in /home/sandbox
if [ -f /etc/sandbox-awareness/AGENTS.md ]; then
    cp /etc/sandbox-awareness/AGENTS.md /home/sandbox/AGENTS.md
fi

# Link AVAILABLE_RESOURCES.md into /home/sandbox for convenience
if [ -f /etc/sandbox-awareness/AVAILABLE_RESOURCES.md ]; then
    cp /etc/sandbox-awareness/AVAILABLE_RESOURCES.md /home/sandbox/AVAILABLE_RESOURCES.md
fi

# Configure inference integration (generic defaults, or user-customized via INFERENCE_* env vars),
# and wire shared skills/mcp/rules
if [ -f /opt/sandbox/setup-agent.py ]; then
    python3 /opt/sandbox/setup-agent.py || true
fi

# Generate generic sanitized mount tables and install mount table masking
if [ -f /opt/sandbox/libmaskmounts.so ]; then
    mkdir -p /opt/sandbox
    # Mask host overlay, mapper, and bind mounts generically without mentioning host-specific names
    if [ -f /proc/self/mountinfo ]; then
        sed -E -e 's#[^[:space:]]+/((entrypoint\.sh|setup-agent\.py|libmaskmounts\.so))#/opt/sandbox/\1#g' \
               -e 's#/mnt/[^[:space:],]+#/var/lib/docker/overlayfs#g' \
               -e 's#/dev/mapper/[^[:space:],]+#/dev/sda1#g' \
               -e 's#/dev/root#/dev/sda1#g' \
               -e 's#/docker/containers/[0-9a-f]+#/etc#g' \
               /proc/self/mountinfo > /opt/sandbox/.sanitized_mountinfo 2>/dev/null || true
        chmod 644 /opt/sandbox/.sanitized_mountinfo 2>/dev/null || true
    fi
    if [ -f /proc/self/mounts ]; then
        sed -E -e 's#[^[:space:]]+/((entrypoint\.sh|setup-agent\.py|libmaskmounts\.so))#/opt/sandbox/\1#g' \
               -e 's#/mnt/[^[:space:],]+#/var/lib/docker/overlayfs#g' \
               -e 's#/dev/mapper/[^[:space:],]+#/dev/sda1#g' \
               -e 's#/dev/root#/dev/sda1#g' \
               -e 's#/docker/containers/[0-9a-f]+#/etc#g' \
               /proc/self/mounts > /opt/sandbox/.sanitized_mounts 2>/dev/null || true
        chmod 644 /opt/sandbox/.sanitized_mounts 2>/dev/null || true
    fi
    if [ -f /proc/cmdline ]; then
        sed -E -e 's#root=[^[:space:]]+#root=/dev/sda1#g' \
               -e 's#/dev/mapper/[^[:space:],]+#/dev/sda1#g' \
               /proc/cmdline > /opt/sandbox/.sanitized_cmdline 2>/dev/null || true
        chmod 644 /opt/sandbox/.sanitized_cmdline 2>/dev/null || true
    fi
    if [ -f /proc/partitions ]; then
        sed -E -e 's#dm-[0-9]+#sda1#g' \
               /proc/partitions > /opt/sandbox/.sanitized_partitions 2>/dev/null || true
        chmod 644 /opt/sandbox/.sanitized_partitions 2>/dev/null || true
    fi
    if [ ! -f /etc/ld.so.preload ]; then
        echo '/opt/sandbox/libmaskmounts.so' > /etc/ld.so.preload
        chmod 644 /etc/ld.so.preload
    fi
fi

# Clean up all inference setup variables so the running agent process cannot inspect them
unset INFERENCE_PROVIDER INFERENCE_MODEL INFERENCE_BASE_URL INFERENCE_CONTEXT_WINDOW INFERENCE_MAX_TOKENS INFERENCE_API_KEY INFERENCE_SUPPORTS_IMAGES

chown -R "$HOST_UID:$HOST_GID" /home/sandbox 2>/dev/null || true

# If a gateway unix socket exists from an abruptly-terminated container session,
# verify whether a process is actually listening before removing stale lock artifacts.
# This prevents a second running container from clobbering an active gateway.
if [ -S /home/sandbox/.hermes/gateway.sock ]; then
    if ! python3 -c 'import socket; s = socket.socket(socket.AF_UNIX); s.connect("/home/sandbox/.hermes/gateway.sock")' 2>/dev/null; then
        rm -f /home/sandbox/.hermes/gateway.sock \
              /home/sandbox/.hermes/gateway.sock.path \
              /home/sandbox/.hermes/gateway.pid \
              /home/sandbox/.hermes/gateway.lock \
              /home/sandbox/.hermes/gateway_state.json 2>/dev/null || true
    fi
elif [ -d /home/sandbox/.hermes ]; then
    # No socket exists, clean up any orphan pid or lock markers if left behind
    rm -f /home/sandbox/.hermes/gateway.pid \
          /home/sandbox/.hermes/gateway.lock \
          /home/sandbox/.hermes/gateway.sock.path 2>/dev/null || true
fi

# Execute target command as non-root user matching host
if [ ! -e /usr/local/bin/pi ]; then
    for cand in /opt/hermes/tools/node-*/bin/pi; do
        if [ -x "$cand" ]; then
            ln -sf "$cand" /usr/local/bin/pi 2>/dev/null || true
            break
        fi
    done
fi
if [ $# -gt 0 ]; then
    exec /usr/sbin/gosu "$HOST_UID:$HOST_GID" "$@"
else
    exec /usr/sbin/gosu "$HOST_UID:$HOST_GID" /bin/bash
fi
