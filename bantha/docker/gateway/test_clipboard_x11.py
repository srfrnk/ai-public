import os
import socket
import struct
import unittest
import zlib

from clipboard_x11 import X11ClipboardServer, read_host_clipboard_png


def make_test_png(width: int, height: int) -> bytes:
    raw_rows = b"".join(b"\x00" + os.urandom(width * 3) for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw_rows, 1))
        + chunk(b"IEND", b"")
    )


def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise EOFError(f"Expected {n} bytes, got {len(buf)}")
        buf.extend(part)
    return bytes(buf)


class X11ClientHelper:
    def __init__(self, host: str, port: int, byte_order: bytes = b"l"):
        self.sock = socket.create_connection((host, port), timeout=5.0)
        self.byte_order = byte_order

    def handshake(self) -> int:
        # 1B order, 1B pad, 2B major=11, 2B minor=0, 2B nlen=0, 2B dlen=0, 2B pad
        req = struct.pack("<cBHHHHH", self.byte_order, 0, 11, 0, 0, 0, 0)
        self.sock.sendall(req)
        hdr = recv_exact(self.sock, 8)
        status, _, _, _, add_len = struct.unpack("<BBHHH", hdr)
        if add_len:
            recv_exact(self.sock, add_len * 4)
        return status

    def intern_atom(self, name: str) -> int:
        raw = name.encode("utf-8")
        pad_len = (4 - (len(raw) % 4)) % 4
        body = struct.pack("<HH", len(raw), 0) + raw + (b"\x00" * pad_len)
        self.sock.sendall(struct.pack("<BBH", 16, 0, 1 + len(body) // 4) + body)
        reply = recv_exact(self.sock, 32)
        code, _, _, _, atom_id = struct.unpack("<BBHII", reply[:12])
        assert code == 1, f"Expected reply=1, got {code}"
        return atom_id

    def convert_selection(self, requestor: int, selection: int, target: int, prop: int, ts: int = 0) -> int:
        body = struct.pack("<IIIII", requestor, selection, target, prop, ts)
        self.sock.sendall(struct.pack("<BBH", 24, 0, 1 + len(body) // 4) + body)
        ev = recv_exact(self.sock, 32)
        code, _, _, _, _, _, _, out_prop = struct.unpack("<BBHIIIII", ev[:24])
        assert code == 31, f"Expected SelectionNotify (31), got {code}"
        return out_prop

    def get_property(self, win: int, prop: int, long_off: int = 0, long_len: int = 0xFFFFFFFF, delete: int = 0):
        body = struct.pack("<IIIII", win, prop, 0, long_off, long_len)
        self.sock.sendall(struct.pack("<BBH", 20, delete, 1 + len(body) // 4) + body)
        hdr = recv_exact(self.sock, 32)
        code, fmt, _, reply_words, t_atom, bytes_after, n_items = struct.unpack("<BBHIIII", hdr[:20])
        assert code == 1, f"Expected GetProperty reply=1, got {code}"
        raw = recv_exact(self.sock, reply_words * 4) if reply_words else b""
        byte_len = n_items * (fmt // 8) if fmt else 0
        return fmt, t_atom, bytes_after, raw[:byte_len]

    def close(self):
        self.sock.close()


class TestX11ClipboardResponder(unittest.TestCase):
    def test_serves_large_png_and_targets(self):
        large_png = make_test_png(700, 600)
        self.assertGreater(len(large_png), 1_000_000)

        srv = X11ClipboardServer("127.0.0.1", 0, image_provider=lambda: large_png)
        srv.start()
        self.addCleanup(srv.stop)

        cli = X11ClientHelper("127.0.0.1", srv.port)
        self.addCleanup(cli.close)
        self.assertEqual(cli.handshake(), 1)

        a_clipboard = cli.intern_atom("CLIPBOARD")
        a_targets = cli.intern_atom("TARGETS")
        a_png = cli.intern_atom("image/png")
        a_prop = cli.intern_atom("GOLANG_DESIGN_DATA")

        # 1. TARGETS lists only TARGETS and image/png
        out_prop = cli.convert_selection(101, a_clipboard, a_targets, a_prop)
        self.assertEqual(out_prop, a_prop)
        fmt, _, rem, data = cli.get_property(101, a_prop, delete=1)
        self.assertEqual(fmt, 32)
        self.assertEqual(rem, 0)
        listed_atoms = struct.unpack(f"<{len(data) // 4}I", data)
        self.assertEqual(set(listed_atoms), {a_targets, a_png})

        # 2. Full single-shot GetProperty (> 1 MiB)
        out_prop = cli.convert_selection(101, a_clipboard, a_png, a_prop)
        self.assertEqual(out_prop, a_prop)
        fmt, t_atom, rem, data = cli.get_property(101, a_prop, 0, 0xFFFFFFFF, delete=0)
        self.assertEqual(fmt, 8)
        self.assertEqual(t_atom, a_png)
        self.assertEqual(rem, 0)
        self.assertEqual(data, large_png)

        # 3. Chunked GetProperty reads via long_offset and bounded long_length
        reconstructed = bytearray()
        long_off = 0
        chunk_words = 16384  # 64 KiB per read
        while True:
            _, _, bytes_after, part = cli.get_property(101, a_prop, long_off, chunk_words, delete=1)
            reconstructed.extend(part)
            if bytes_after == 0:
                break
            long_off += chunk_words
        self.assertEqual(bytes(reconstructed), large_png)

    def test_blocks_text_targets_even_when_clipboard_requested(self):
        tiny_png = make_test_png(2, 2)
        srv = X11ClipboardServer("127.0.0.1", 0, image_provider=lambda: tiny_png)
        srv.start()
        self.addCleanup(srv.stop)

        cli = X11ClientHelper("127.0.0.1", srv.port)
        self.addCleanup(cli.close)
        self.assertEqual(cli.handshake(), 1)

        a_clipboard = cli.intern_atom("CLIPBOARD")
        a_prop = cli.intern_atom("GOLANG_DESIGN_DATA")
        for text_target in ("UTF8_STRING", "STRING", "text/plain", "TEXT"):
            t_id = cli.intern_atom(text_target)
            out_prop = cli.convert_selection(102, a_clipboard, t_id, a_prop)
            self.assertEqual(out_prop, 0, f"Target {text_target} must return property None (0)")

    def test_allows_text_targets_only_when_explicitly_opted_in(self):
        srv = X11ClipboardServer(
            "127.0.0.1",
            0,
            image_provider=lambda: None,
            allow_text=True,
            text_provider=lambda: b"hello from host clipboard",
        )
        srv.start()
        self.addCleanup(srv.stop)

        cli = X11ClientHelper("127.0.0.1", srv.port)
        self.addCleanup(cli.close)
        self.assertEqual(cli.handshake(), 1)

        a_clipboard = cli.intern_atom("CLIPBOARD")
        a_utf8 = cli.intern_atom("UTF8_STRING")
        a_prop = cli.intern_atom("CLIP_PROP")
        out_prop = cli.convert_selection(109, a_clipboard, a_utf8, a_prop)
        self.assertEqual(out_prop, a_prop)
        fmt, t_atom, rem, payload = cli.get_property(109, a_prop)
        self.assertEqual(fmt, 8)
        self.assertEqual(t_atom, a_utf8)
        self.assertEqual(rem, 0)
        self.assertEqual(payload, b"hello from host clipboard")

    def test_empty_or_non_image_clipboard_returns_property_none(self):
        for payload in (None, b"", b"secret-password-text"):
            srv = X11ClipboardServer("127.0.0.1", 0, image_provider=lambda p=payload: p)
            srv.start()
            self.addCleanup(srv.stop)

            cli = X11ClientHelper("127.0.0.1", srv.port)
            self.addCleanup(cli.close)
            self.assertEqual(cli.handshake(), 1)

            a_clipboard = cli.intern_atom("CLIPBOARD")
            a_png = cli.intern_atom("image/png")
            a_prop = cli.intern_atom("GOLANG_DESIGN_DATA")
            out_prop = cli.convert_selection(103, a_clipboard, a_png, a_prop)
            self.assertEqual(out_prop, 0)

    def test_rejects_disallowed_opcodes_and_big_endian(self):
        srv = X11ClipboardServer("127.0.0.1", 0, image_provider=lambda: None)
        srv.start()
        self.addCleanup(srv.stop)

        # Big-endian setup ('B' = 0x42) rejected cleanly
        be_cli = X11ClientHelper("127.0.0.1", srv.port, byte_order=b"B")
        self.addCleanup(be_cli.close)
        self.assertEqual(be_cli.handshake(), 0)

        # Disallowed opcodes receive 32-byte X11 BadRequest error (code=0, error_code=1)
        cli = X11ClientHelper("127.0.0.1", srv.port)
        self.addCleanup(cli.close)
        self.assertEqual(cli.handshake(), 1)

        # Op 22: SetSelectionOwner is accepted as an isolated no-op (no error reply)
        cli.sock.sendall(struct.pack("<BBHIII", 22, 0, 4, 100, 69, 0))

        # Op 73: GetImage (5 words payload) -> still rejected with BadRequest
        cli.sock.sendall(struct.pack("<BBHIIIII", 73, 2, 6, 1, 0, 10, 0, 0xFFFFFFFF))
        err2 = recv_exact(cli.sock, 32)
        self.assertEqual(err2[0], 0)
        self.assertEqual(err2[1], 1)

    def test_ignores_ambient_test_png_env_var(self):
        import tempfile
        png = make_test_png(2, 2)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tf.write(png)
            tf_path = tf.name
        self.addCleanup(lambda: os.path.exists(tf_path) and os.unlink(tf_path))

        old_env = os.environ.copy()
        try:
            os.environ["BANTHA_CLIPBOARD_TEST_PNG"] = tf_path
            os.environ.pop("WAYLAND_DISPLAY", None)
            os.environ.pop("DISPLAY", None)
            self.assertIsNone(read_host_clipboard_png())
        finally:
            os.environ.clear()
            os.environ.update(old_env)

    def test_caps_stored_properties_per_connection(self):
        png = make_test_png(4, 4)
        srv = X11ClipboardServer("127.0.0.1", 0, image_provider=lambda: png)
        srv.start()
        self.addCleanup(srv.stop)

        cli = X11ClientHelper("127.0.0.1", srv.port)
        self.addCleanup(cli.close)
        self.assertEqual(cli.handshake(), 1)

        a_clipboard = cli.intern_atom("CLIPBOARD")
        a_png = cli.intern_atom("image/png")
        prop_atoms = [cli.intern_atom(f"PROP_{i}") for i in range(12)]
        for pa in prop_atoms:
            self.assertEqual(cli.convert_selection(200, a_clipboard, a_png, pa), pa)

        # Oldest 4 evicted (fmt == 0), newest 8 retained (fmt == 8)
        for evicted_pa in prop_atoms[:4]:
            fmt, _, _, data = cli.get_property(200, evicted_pa, delete=0)
            self.assertEqual(fmt, 0)
            self.assertEqual(data, b"")
        for kept_pa in prop_atoms[4:]:
            fmt, _, _, data = cli.get_property(200, kept_pa, delete=0)
            self.assertEqual(fmt, 8)
            self.assertEqual(data, png)

    def test_cross_connection_icccm_text_roundtrip_without_host_access(self):
        srv = X11ClipboardServer("127.0.0.1", 0, image_provider=lambda: None)
        srv.start()
        self.addCleanup(srv.stop)

        cli1 = X11ClientHelper("127.0.0.1", srv.port)
        self.addCleanup(cli1.close)
        self.assertEqual(cli1.handshake(), 1)

        cli2 = X11ClientHelper("127.0.0.1", srv.port)
        self.addCleanup(cli2.close)
        self.assertEqual(cli2.handshake(), 1)

        # Register windows via CreateWindow (op 1)
        cli1.sock.sendall(struct.pack("<BBHI", 1, 0, 2, 100))
        cli2.sock.sendall(struct.pack("<BBHI", 1, 0, 2, 300))

        a_clipboard = cli1.intern_atom("CLIPBOARD")
        a_utf8 = cli2.intern_atom("UTF8_STRING")
        a_prop = cli2.intern_atom("BANTHA_COPY")

        # Before ownership is claimed, text targets are rejected (no host text access)
        self.assertEqual(cli2.convert_selection(300, a_clipboard, a_utf8, a_prop), 0)

        # cli1 claims ownership (op 22: SetSelectionOwner)
        cli1.sock.sendall(struct.pack("<BBHIII", 22, 0, 4, 100, a_clipboard, 0))
        cli1.sock.sendall(struct.pack("<BBH", 43, 0, 1))
        recv_exact(cli1.sock, 32)

        # cli2 sees owner 100 via GetSelectionOwner (op 23)
        cli2.sock.sendall(struct.pack("<BBHI", 23, 0, 2, a_clipboard))
        owner_reply = recv_exact(cli2.sock, 32)
        self.assertEqual(struct.unpack("<I", owner_reply[8:12])[0], 100)

        # cli2 requests ConvertSelection (op 24) -> forwarded to cli1 as SelectionRequest (event 30)
        cli2.sock.sendall(struct.pack("<BBHIIIII", 24, 0, 6, 300, a_clipboard, a_utf8, a_prop, 0))
        req_ev = recv_exact(cli1.sock, 32)
        self.assertEqual(req_ev[0], 30)
        _, _, _, _, ev_owner, ev_req, ev_sel, ev_target, ev_prop = struct.unpack("<BBHIIIIII", req_ev[:28])
        self.assertEqual((ev_owner, ev_req, ev_sel, ev_target, ev_prop), (100, 300, a_clipboard, a_utf8, a_prop))

        # cli1 writes payload via ChangeProperty (op 18) and notifies via SendEvent (op 25)
        payload = b"hello sandbox"
        padded = payload + (b"\x00" * ((4 - (len(payload) % 4)) % 4))
        cp_words = 6 + len(padded) // 4
        cli1.sock.sendall(
            struct.pack("<BBHIIIBBBBI", 18, 0, cp_words, 300, a_prop, a_utf8, 8, 0, 0, 0, len(payload))
            + padded
        )
        notify_ev = struct.pack("<BBHIIIII", 31, 0, 0, 0, 300, a_clipboard, a_utf8, a_prop) + (b"\x00" * 8)
        cli1.sock.sendall(struct.pack("<BBHII", 25, 0, 11, 300, 0) + notify_ev)

        # cli2 receives SelectionNotify and reads back the exact bytes via GetProperty
        got_ev = recv_exact(cli2.sock, 32)
        self.assertEqual(got_ev[0], 31)
        fmt, _, _, data = cli2.get_property(300, a_prop, delete=1)
        self.assertEqual(fmt, 8)
        self.assertEqual(data, payload)


if __name__ == "__main__":
    unittest.main()
