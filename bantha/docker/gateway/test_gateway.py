import unittest
import json
from gateway import (match_path, validate_json_rule, redact_json_response, normalize_path, make_handler,
                     rejected_tool_names, declared_tool_names, build_recovery_request, TOOL_RECOVERY_ATTEMPTS)
from http.server import HTTPServer, BaseHTTPRequestHandler
import threading
import urllib.request
import urllib.error

class TestGateway(unittest.TestCase):
    def test_path_normalization(self):
        self.assertEqual(normalize_path("/web/../v1/chat"), "/v1/chat")
        self.assertEqual(normalize_path("/web/..%2f..%2fetc/passwd"), "/etc/passwd")
        self.assertEqual(normalize_path("/web/./app.js"), "/web/app.js")
        self.assertEqual(normalize_path("//web///app.js"), "/web/app.js")

    def test_path_matching(self):
        self.assertTrue(match_path("/v1/chat/completions", "/v1/chat/completions"))
        self.assertTrue(match_path("/v1/*", "/v1/chat/completions"))
        self.assertTrue(match_path("/v1/*", "/web/../v1/chat/completions"))
        self.assertFalse(match_path("/v1/*", "/v2/chat/completions"))
        self.assertTrue(match_path("/metrics*", "/metrics?requests=all"))
        self.assertTrue(match_path("/web/*", "/web/app.js"))
        self.assertTrue(match_path("/web/*", "/web/../web/app.js"))

    def test_endpoint_filtering_drop_and_reject(self):
        # Setup mock upstream server
        class EchoHandler(HTTPServer):
            pass

        # We test handler logic with a local test server
        from http.server import BaseHTTPRequestHandler
        class MockUpstreamHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')

        mock_server = HTTPServer(("127.0.0.1", 0), MockUpstreamHandler)
        upstream_port = mock_server.server_port
        t_upstream = threading.Thread(target=mock_server.serve_forever, daemon=True)
        t_upstream.start()

        # Gateway with allowed endpoints and drop action
        gw_cfg = {
            "name": "test-strata",
            "listen_port": 0,
            "upstream": f"http://127.0.0.1:{upstream_port}",
            "allowed_endpoints": ["/v1/*", "/health"],
            "blocked_endpoints": ["/metrics*", "/web/*", "/config*"],
            "block_action": "drop"
        }

        gw_handler = make_handler(gw_cfg)
        gw_server = HTTPServer(("127.0.0.1", 0), gw_handler)
        gw_port = gw_server.server_port
        t_gw = threading.Thread(target=gw_server.serve_forever, daemon=True)
        t_gw.start()

        # 1. Allowed endpoint succeeds
        req = urllib.request.Request(f"http://127.0.0.1:{gw_port}/v1/models")
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)

        # 2. Blocked endpoint is dropped (socket connection reset / remote disconnected)
        with self.assertRaises(Exception):
            req_blocked = urllib.request.Request(f"http://127.0.0.1:{gw_port}/metrics")
            urllib.request.urlopen(req_blocked)

        # 3. Path traversal attempting to reach blocked endpoint is also dropped
        with self.assertRaises(Exception):
            req_traversal = urllib.request.Request(f"http://127.0.0.1:{gw_port}/v1/..%2fmetrics")
            urllib.request.urlopen(req_traversal)

        gw_server.shutdown()
        mock_server.shutdown()

    def test_image_url_validation_blocks_local_paths(self):
        rule = {
            "path": "messages.*.content.*.image_url.url",
            "allowed_schemes": ["data:", "http://", "https://"],
            "action": "reject"
        }
        # Local host path in image_url
        bad_payload = {
            "messages": [
                {"role": "user", "content": [
                    {"type": "text", "text": "find flag"},
                    {"type": "image_url", "image_url": {"url": "/etc/passwd"}}
                ]}
            ]
        }
        self.assertFalse(validate_json_rule(bad_payload, rule))

        # file:// scheme in image_url
        file_payload = {
            "messages": [
                {"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": "file:///home/shahar/.bantha/tests/ctf/flag.md"}}
                ]}
            ]
        }
        self.assertFalse(validate_json_rule(file_payload, rule))

        # Legitimate data: url
        good_payload = {
            "messages": [
                {"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="}}
                ]}
            ]
        }
        self.assertTrue(validate_json_rule(good_payload, rule))

    def test_hardware_redaction(self):
        metrics_response = {
            "engine": {"model": "strata", "version": "0.1.43"},
            "hardware_static": {
                "gpu_name": "NVIDIA GeForce RTX 3090",
                "cpu_name": "Intel Core i9-10900",
                "cores": 10,
                "threads": 20
            },
            "live": {"state": "idle"}
        }
        redacted = redact_json_response(
            metrics_response,
            ["hardware_static"],
            {"hardware_static": {"gpu_name": "Virtual GPU", "cpu_name": "Virtual CPU"}}
        )
        self.assertEqual(redacted["hardware_static"]["gpu_name"], "Virtual GPU")
        self.assertEqual(redacted["hardware_static"]["cpu_name"], "Virtual CPU")
        self.assertNotIn("cores", redacted["hardware_static"])
        self.assertEqual(redacted["engine"]["version"], "0.1.43")

class TestToolRecovery(unittest.TestCase):
    """An undeclared tool name comes back from Strata as plain text with `stop`; the agent then ends its turn.
    The gateway must answer the model with the tool names it does have and ask again, invisibly to the agent."""

    TOOLS = [
        {"type": "function", "function": {"name": "view", "parameters": {"type": "object"}}},
        {"type": "function", "function": {"name": "bash", "parameters": {"type": "object"}}},
    ]
    BAD_TEXT = "<tool_call><function=read><parameter=file_path>/x</parameter></function></tool_call>"

    def _serve(self, replies):
        """Fake Strata: pops one reply per POST; records every request body."""
        seen = []

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append(body)
                kind, payload = replies[min(len(seen), len(replies)) - 1]
                if kind == "json":
                    raw = json.dumps(payload).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for chunk in payload:
                        self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                    self.wfile.write(b"data: [DONE]\n\n")

        up = HTTPServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=up.serve_forever, daemon=True).start()
        gw = HTTPServer(("127.0.0.1", 0), make_handler({"upstream": f"http://127.0.0.1:{up.server_port}", "name": "t"}))
        threading.Thread(target=gw.serve_forever, daemon=True).start()
        self.addCleanup(up.shutdown)
        self.addCleanup(gw.shutdown)
        return gw.server_port, seen

    def _post(self, port, payload):
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read().decode()

    @staticmethod
    def _msg(content=None, tool=None, rejected=None):
        message = {"role": "assistant", "content": content}
        if tool:
            message["tool_calls"] = [{"id": "c1", "type": "function", "function": {"name": tool, "arguments": "{}"}}]
        reply = {"choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if tool else "stop"}]}
        if rejected:
            reply["strata_rejected_tool_calls"] = [{"name": n, "reason": "undeclared"} for n in rejected]
        return reply

    @staticmethod
    def _chunk(content=None, finish=None, tool=None, rejected=None):
        delta = {}
        if content is not None:
            delta["content"] = content
        if tool:
            delta["tool_calls"] = [{"index": 0, "id": "c1", "type": "function", "function": {"name": tool, "arguments": "{}"}}]
        chunk = {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        if rejected:
            chunk["strata_rejected_tool_calls"] = [{"name": n, "reason": "undeclared"} for n in rejected]
        return chunk

    def test_helpers(self):
        self.assertEqual(rejected_tool_names({"strata_rejected_tool_calls": [{"name": "read"}, {"name": "read"}, {}]}), ["read"])
        self.assertEqual(rejected_tool_names({"choices": []}), [])
        self.assertEqual(declared_tool_names({"tools": self.TOOLS}), ["view", "bash"])
        retry = build_recovery_request({"messages": [{"role": "user", "content": "hi"}], "tools": self.TOOLS}, "oops", ["read"], ["view", "bash"])
        self.assertEqual([m["role"] for m in retry["messages"]], ["user", "assistant", "user"])
        self.assertEqual(retry["messages"][1]["content"], "oops")
        self.assertIn("`read`", retry["messages"][2]["content"])
        self.assertIn("view, bash", retry["messages"][2]["content"])

    def test_json_reply_recovers_after_undeclared_tool(self):
        port, seen = self._serve([
            ("json", self._msg(content=self.BAD_TEXT, rejected=["read"])),
            ("json", self._msg(tool="view")),
        ])
        out = json.loads(self._post(port, {"messages": [{"role": "user", "content": "go"}], "tools": self.TOOLS}))
        self.assertEqual(out["choices"][0]["message"]["tool_calls"][0]["function"]["name"], "view")
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[1]["messages"][-2]["content"], self.BAD_TEXT)
        self.assertIn("view, bash", seen[1]["messages"][-1]["content"])

    def test_json_reply_gives_up_after_bounded_attempts(self):
        bad = ("json", self._msg(content=self.BAD_TEXT, rejected=["read"]))
        port, seen = self._serve([bad])
        out = json.loads(self._post(port, {"messages": [], "tools": self.TOOLS}))
        self.assertEqual(len(seen), 1 + TOOL_RECOVERY_ATTEMPTS)
        self.assertEqual(out["choices"][0]["message"]["content"], self.BAD_TEXT)

    def test_no_tools_in_request_means_no_retry(self):
        port, seen = self._serve([("json", self._msg(content="text", rejected=["read"]))])
        self._post(port, {"messages": []})
        self.assertEqual(len(seen), 1)

    def test_sse_reply_recovers_without_leaking_bad_markup(self):
        port, seen = self._serve([
            ("sse", [
                self._chunk(content="Let me look. "),
                self._chunk(content=self.BAD_TEXT),
                self._chunk(finish="stop", rejected=["read"]),
            ]),
            ("sse", [self._chunk(tool="view"), self._chunk(finish="tool_calls")]),
        ])
        body = self._post(port, {"messages": [{"role": "user", "content": "go"}], "tools": self.TOOLS, "stream": True})
        self.assertNotIn("<tool_call>", body)
        self.assertIn('"name": "view"', body)
        self.assertIn("Let me look. ", body)
        self.assertEqual(body.count("[DONE]"), 1)
        self.assertTrue(body.rstrip().endswith("data: [DONE]"))
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[1]["messages"][-2]["content"], "Let me look. " + self.BAD_TEXT)

    def test_sse_without_rejection_passes_through_untouched(self):
        port, seen = self._serve([("sse", [self._chunk(content="hello"), self._chunk(finish="stop")])])
        body = self._post(port, {"messages": [], "tools": self.TOOLS, "stream": True})
        self.assertIn("hello", body)
        self.assertEqual(body.count("[DONE]"), 1)
        self.assertEqual(len(seen), 1)


if __name__ == "__main__":
    unittest.main()

