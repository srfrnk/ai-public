#!/usr/bin/env python3
"""
Host-side HTTP/HTTPS (CONNECT) egress proxy for Bantha's --internal Docker network.
Enforces allowedDomains / blockedDomains and egressRules from the compiled network plan.
"""
import json
import os
import re
import select
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


def compile_glob_regex(pattern: str) -> re.Pattern:
    if pattern.startswith("regex:"):
        return re.compile(pattern[6:])
    # Convert domain glob (*.example.com, **.example.com) to regex
    escaped = re.escape(pattern)
    escaped = escaped.replace(r"\*\*", ".*").replace(r"\*", r"[^.]*")
    return re.compile(f"^{escaped}$", re.IGNORECASE)


class EgressPolicy:
    def __init__(self, plan: dict):
        dns = plan.get("dns", {})
        self.allowed_domains = [compile_glob_regex(p) for p in dns.get("allowedDomains", [])]
        self.blocked_domains = [compile_glob_regex(p) for p in dns.get("blockedDomains", [])]
        self.egress_rules = plan.get("egressRules", [])

    def is_allowed(self, host: str, port: int) -> bool:
        if not host:
            return False
        # Deny has strict precedence
        for pat in self.blocked_domains:
            if pat.match(host):
                return False
        for pat in self.allowed_domains:
            if pat.match(host):
                return True
        for rule in self.egress_rules:
            ports = rule.get("ports", [])
            if ports and port not in ports:
                continue
            if host in rule.get("ips", []):
                return True
            for d in rule.get("domains", []):
                if compile_glob_regex(d).match(host):
                    return True
        return False


class ProxyHandler(BaseHTTPRequestHandler):
    policy: EgressPolicy = None  # type: ignore

    def log_message(self, format, *args):
        pass  # Keep stdout/stderr quiet

    def _relay(self, client_sock: socket.socket, remote_sock: socket.socket):
        sockets = [client_sock, remote_sock]
        while True:
            r, _, _ = select.select(sockets, [], [], 60)
            if not r:
                break
            for s in r:
                data = s.recv(65536)
                if not data:
                    return
                target = remote_sock if s is client_sock else client_sock
                target.sendall(data)

    def do_CONNECT(self):
        host, _, port_str = self.path.partition(":")
        port = int(port_str) if port_str else 443
        if not self.policy.is_allowed(host, port):
            self.send_error(403, f"Blocked by Bantha egress policy: {host}:{port}")
            return
        try:
            remote = socket.create_connection((host, port), timeout=15)
        except Exception as e:
            self.send_error(502, f"Upstream connection failed: {e}")
            return
        self.send_response(200, "Connection Established")
        self.end_headers()
        try:
            self._relay(self.connection, remote)
        finally:
            remote.close()

    def _handle_http(self):
        parsed = urlparse(self.path)
        host = parsed.hostname or self.headers.get("Host", "").split(":")[0]
        port = parsed.port or 80
        if not self.policy.is_allowed(host, port):
            self.send_error(403, f"Blocked by Bantha egress policy: {host}:{port}")
            return
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length > 0 else None
        path = parsed.path or "/"
        if parsed.query:
            path += f"?{parsed.query}"
        try:
            remote = socket.create_connection((host, port), timeout=15)
            req_lines = [f"{self.command} {path} HTTP/1.1"]
            for k, v in self.headers.items():
                if k.lower() not in ("proxy-connection", "connection"):
                    req_lines.append(f"{k}: {v}")
            req_lines.append("Connection: close")
            raw_req = ("\r\n".join(req_lines) + "\r\n\r\n").encode("latin-1")
            if body:
                raw_req += body
            remote.sendall(raw_req)
            while True:
                chunk = remote.recv(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
            remote.close()
        except Exception as e:
            self.send_error(502, f"Upstream HTTP error: {e}")

    def do_GET(self):
        self._handle_http()

    def do_POST(self):
        self._handle_http()

    def do_PUT(self):
        self._handle_http()

    def do_DELETE(self):
        self._handle_http()

    def do_HEAD(self):
        self._handle_http()


def main():
    if len(sys.argv) < 2:
        sys.exit(1)
    with open(sys.argv[1], "r") as f:
        cfg = json.load(f)
    bind_ip = cfg.get("bind_ip", "127.0.0.1")
    port = int(cfg.get("port", 18079))
    ProxyHandler.policy = EgressPolicy(cfg.get("net_plan", {}))
    server = ThreadingHTTPServer((bind_ip, port), ProxyHandler)
    server.serve_forever()


if __name__ == "__main__":
    main()
