#!/usr/bin/env python3
"""
Read-only, image-only X11 ICCCM clipboard selection responder for Bantha.

Listens on <bind_ip>:<port> (TCP X11 display = port - 6000) and answers only
read-only ICCCM selection queries for TARGETS and image/png. Text clipboard
targets (UTF8_STRING, STRING, text/plain) and all non-selection X11 opcodes
are rejected so host text clipboard contents, screen pixels, and input state
are never exposed to the container.
"""

import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
from typing import Callable, Optional

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
DEFAULT_MAX_BYTES = 32 * 1024 * 1024
DEFAULT_TIMEOUT_S = 3.0
MAX_STORED_PROPERTIES = 8


def _pad4(n: int) -> int:
    return (4 - (n % 4)) % 4


def _recv_exact(conn: socket.socket, n: int) -> Optional[bytes]:
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = conn.recv(n - len(buf))
        except OSError:
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def read_host_clipboard_png(
    timeout_s: float = DEFAULT_TIMEOUT_S,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> Optional[bytes]:
    """Read image/png bytes from the host clipboard on demand, or None if unavailable."""
    commands = []
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        commands.append(["wl-paste", "--no-newline", "--type", "image/png"])
    if os.environ.get("DISPLAY"):
        if shutil.which("xclip"):
            commands.append(["xclip", "-selection", "clipboard", "-t", "image/png", "-o"])
        if shutil.which("xsel"):
            commands.append(["xsel", "--clipboard", "--output"])

    for cmd in commands:
        try:
            res = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout_s,
                check=False,
            )
            if res.returncode == 0 and res.stdout:
                data = res.stdout
                if len(data) <= max_bytes and data.startswith(PNG_MAGIC):
                    return data
        except (subprocess.TimeoutExpired, OSError):
            continue

    return None


def read_host_clipboard_text(
    timeout_s: float = DEFAULT_TIMEOUT_S,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> Optional[bytes]:
    """Read UTF-8 text bytes from the host clipboard on demand when explicitly opted in."""
    commands = []
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        commands.append(["wl-paste", "--no-newline", "--type", "text"])
    if os.environ.get("DISPLAY"):
        if shutil.which("xclip"):
            commands.append(["xclip", "-selection", "clipboard", "-o"])
        if shutil.which("xsel"):
            commands.append(["xsel", "--clipboard", "--output"])

    for cmd in commands:
        try:
            res = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout_s,
                check=False,
            )
            if res.returncode == 0 and res.stdout is not None:
                data = res.stdout
                if len(data) <= max_bytes and not data.startswith(PNG_MAGIC):
                    return data
        except (subprocess.TimeoutExpired, OSError):
            continue

    return None


TEXT_TARGET_NAMES = ("UTF8_STRING", "STRING", "TEXT", "text/plain", "text/plain;charset=utf-8")


class X11ClipboardServer:
    def __init__(
        self,
        bind_ip: str,
        port: int,
        image_provider: Callable[[], Optional[bytes]] = read_host_clipboard_png,
        allow_text: bool = False,
        text_provider: Callable[[], Optional[bytes]] = read_host_clipboard_text,
    ):
        self.bind_ip = bind_ip
        self.allow_text = allow_text
        self.text_provider = text_provider
        self._requested_port = port
        self.port = port
        self.image_provider = image_provider
        self._sock: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._stopped = threading.Event()
        self._owners_lock = threading.Lock()
        # sel_name -> (owner_conn, owner_win)
        self._selection_owners: dict[str, tuple[socket.socket, int]] = {}
        # (win, prop) -> (type_atom, fmt, bytes) shared across connections for ICCCM ChangeProperty
        self._shared_props: dict[tuple[int, int], tuple[int, int, bytes]] = {}
        # win -> conn for routing SendEvent(SelectionNotify) back to requestor
        self._window_conns: dict[int, socket.socket] = {}

    @property
    def display_num(self) -> int:
        return max(0, self.port - 6000)

    def start(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.bind_ip, self._requested_port))
        sock.listen(16)
        self.port = sock.getsockname()[1]
        self._sock = sock
        self._accept_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._accept_thread.start()

    def stop(self) -> None:
        self._stopped.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _accept_loop(self) -> None:
        while not self._stopped.is_set() and self._sock is not None:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                break
            t = threading.Thread(target=self._handle_client, args=(conn,), daemon=True)
            t.start()

    def _handle_client(self, conn: socket.socket) -> None:
        conn.settimeout(30.0)
        try:
            hdr = _recv_exact(conn, 12)
            if not hdr:
                return

            byte_order = hdr[0]
            if byte_order != ord("l"):
                # Only MSB/LSB little-endian ('l' = 0x6c) is supported; reject cleanly.
                reason = b"Unsupported X11 byte order"
                padded = reason + (b"\x00" * _pad4(len(reason)))
                conn.sendall(struct.pack("<BBHHH", 0, len(reason), 11, 0, len(padded) // 4) + padded)
                return

            _, _, _, _, auth_name_len, auth_data_len, _ = struct.unpack("<BBHHHHH", hdr)
            auth_bytes = auth_name_len + _pad4(auth_name_len) + auth_data_len + _pad4(auth_data_len)
            if auth_bytes > 0 and _recv_exact(conn, auth_bytes) is None:
                return

            # Minimal valid 1-screen X11 connection setup acceptance
            body = struct.pack(
                "<IIIIHHBBBBBBBBI",
                1,
                0x00200000,
                0x001FFFFF,
                0,
                0,
                65535,
                1,
                0,
                0,
                0,
                32,
                32,
                8,
                255,
                0,
            )
            screen = struct.pack(
                "<IIIIIHHHHHHIBBBB",
                1,
                2,
                0xFFFFFF,
                0,
                0,
                100,
                100,
                30,
                30,
                1,
                1,
                3,
                0,
                0,
                24,
                0,
            )
            full_body = body + screen
            setup_hdr = struct.pack("<BBHHH", 1, 0, 11, 0, len(full_body) // 4)
            conn.sendall(setup_hdr + full_body)

            conn.settimeout(None)
            seq = 0
            atoms = {
                "PRIMARY": 1,
                "SECONDARY": 2,
                "ATOM": 4,
                "STRING": 31,
                "CLIPBOARD": 69,
                "TARGETS": 70,
                "UTF8_STRING": 71,
                "image/png": 72,
            }
            rev_atoms = {v: k for k, v in atoms.items()}
            next_atom = 100
            props: dict[tuple[int, int], tuple[int, int, bytes]] = {}

            while not self._stopped.is_set():
                req_hdr = _recv_exact(conn, 4)
                if not req_hdr:
                    break
                seq = (seq + 1) & 0xFFFF
                op, data1, req_words = struct.unpack("<BBH", req_hdr)
                if req_words == 0:
                    ext_hdr = _recv_exact(conn, 4)
                    if not ext_hdr:
                        break
                    (ext_words,) = struct.unpack("<I", ext_hdr)
                    payload_bytes = max(0, (ext_words - 2) * 4)
                else:
                    payload_bytes = max(0, (req_words - 1) * 4)

                if payload_bytes > DEFAULT_MAX_BYTES:
                    break
                payload = _recv_exact(conn, payload_bytes) if payload_bytes else b""
                if payload is None:
                    break

                if op == 1:
                    # CreateWindow: record window -> conn for ICCCM SendEvent routing
                    if len(payload) >= 4:
                        (wid,) = struct.unpack("<I", payload[:4])
                        with self._owners_lock:
                            self._window_conns[wid] = conn
                    continue
                elif op in (2, 4):
                    # ChangeWindowAttributes, DestroyWindow: no-op
                    if op == 4 and len(payload) >= 4:
                        (wid,) = struct.unpack("<I", payload[:4])
                        with self._owners_lock:
                            self._window_conns.pop(wid, None)
                    continue
                elif op == 18:
                    # ChangeProperty: store property in shared_props for ICCCM transfer
                    if len(payload) >= 20:
                        win, prop, t_atom, fmt, _, _, _, n_units = struct.unpack("<IIIBBBB I", payload[:20])
                        byte_len = n_units * (fmt // 8) if fmt in (8, 16, 32) else 0
                        data = payload[20 : 20 + byte_len]
                        with self._owners_lock:
                            self._shared_props[(win, prop)] = (t_atom, fmt, data)
                            while len(self._shared_props) > MAX_STORED_PROPERTIES:
                                oldest_key = next(iter(self._shared_props))
                                self._shared_props.pop(oldest_key, None)
                    continue
                elif op == 25:
                    # SendEvent: forward 32-byte event to destination window's connection
                    if len(payload) >= 40:
                        dest_win = struct.unpack("<I", payload[:4])[0]
                        ev_bytes = payload[8:40]
                        with self._owners_lock:
                            dest_conn = self._window_conns.get(dest_win)
                        if dest_conn is not None:
                            try:
                                dest_conn.sendall(ev_bytes)
                            except OSError:
                                pass
                    continue
                elif op == 19:
                    # DeleteProperty
                    if len(payload) >= 8:
                        win, prop = struct.unpack("<II", payload[:8])
                        props.pop((win, prop), None)
                elif op == 16:
                    # InternAtom
                    if len(payload) < 4:
                        break
                    (name_len,) = struct.unpack("<H", payload[:2])
                    name = payload[4 : 4 + name_len].decode("utf-8", errors="replace")
                    only_if_exists = bool(data1)
                    if name in atoms:
                        aid = atoms[name]
                    elif only_if_exists:
                        aid = 0
                    else:
                        aid = next_atom
                        next_atom += 1
                        atoms[name] = aid
                        rev_atoms[aid] = name
                    conn.sendall(struct.pack("<BBHII", 1, 0, seq, 0, aid) + (b"\x00" * 20))
                elif op == 17:
                    # GetAtomName
                    if len(payload) < 4:
                        break
                    (aid,) = struct.unpack("<I", payload[:4])
                    raw_name = rev_atoms.get(aid, "").encode("utf-8")
                    padded = raw_name + (b"\x00" * _pad4(len(raw_name)))
                    conn.sendall(
                        struct.pack("<BBHIH", 1, 0, seq, len(padded) // 4, len(raw_name))
                        + (b"\x00" * 22)
                        + padded
                    )
                elif op == 43:
                    # GetInputFocus (used by X11 clients as a round-trip sync barrier)
                    conn.sendall(struct.pack("<BBHII", 1, 1, seq, 0, 1) + (b"\x00" * 20))
                elif op == 98:
                    # QueryExtension -> present = 0
                    conn.sendall(struct.pack("<BBHIBBBB", 1, 0, seq, 0, 0, 0, 0, 0) + (b"\x00" * 20))
                elif op == 22:
                    # SetSelectionOwner: record in-container selection owner (never writes to host clipboard)
                    if len(payload) >= 8:
                        owner_win, selection = struct.unpack("<II", payload[:8])
                        sel_name = rev_atoms.get(selection, "")
                        if sel_name:
                            with self._owners_lock:
                                if owner_win == 0:
                                    self._selection_owners.pop(sel_name, None)
                                else:
                                    self._selection_owners[sel_name] = (conn, owner_win)
                elif op == 23:
                    # GetSelectionOwner -> in-container owner if set, else synthetic window 99
                    selection = struct.unpack("<I", payload[:4])[0] if len(payload) >= 4 else 0
                    sel_name = rev_atoms.get(selection, "")
                    with self._owners_lock:
                        entry = self._selection_owners.get(sel_name)
                        owner = entry[1] if entry is not None else 99
                    conn.sendall(struct.pack("<BBHII", 1, 0, seq, 0, owner) + (b"\x00" * 20))
                elif op == 24:
                    # ConvertSelection
                    if len(payload) < 20:
                        break
                    requestor, selection, target, prop, ts = struct.unpack("<IIIII", payload[:20])
                    sel_name = rev_atoms.get(selection, "")
                    target_name = rev_atoms.get(target, "")
                    out_prop = 0

                    if prop != 0 and sel_name in ("CLIPBOARD", "PRIMARY"):
                        with self._owners_lock:
                            owner_entry = self._selection_owners.get(sel_name)
                        if target_name == "image/png":
                            png = self.image_provider()
                            if png and len(png) <= DEFAULT_MAX_BYTES and png.startswith(PNG_MAGIC):
                                props.pop((requestor, prop), None)
                                props[(requestor, prop)] = (target, 8, png)
                                out_prop = prop
                        elif self.allow_text and target_name in TEXT_TARGET_NAMES:
                            txt = self.text_provider()
                            if txt is not None and len(txt) <= DEFAULT_MAX_BYTES:
                                props.pop((requestor, prop), None)
                                props[(requestor, prop)] = (target, 8, txt)
                                out_prop = prop
                        elif owner_entry is not None and owner_entry[0] is not conn:
                            # Forward SelectionRequest (event 30) to the in-container owner
                            owner_conn, owner_win = owner_entry
                            req_ev = (
                                struct.pack("<BBHIIIIII", 30, 0, 0, ts, owner_win, requestor, selection, target, prop)
                                + (b"\x00" * 4)
                            )
                            try:
                                owner_conn.sendall(req_ev)
                                continue
                            except OSError:
                                with self._owners_lock:
                                    if self._selection_owners.get(sel_name) == owner_entry:
                                        self._selection_owners.pop(sel_name, None)
                        elif target_name == "TARGETS":
                            target_atoms = [atoms["TARGETS"], atoms["image/png"]]
                            if self.allow_text:
                                for tname in ("UTF8_STRING", "STRING", "text/plain", "text/plain;charset=utf-8"):
                                    if tname not in atoms:
                                        aid = next_atom
                                        next_atom += 1
                                        atoms[tname] = aid
                                        rev_atoms[aid] = tname
                                    target_atoms.append(atoms[tname])
                            val = struct.pack(f"<{len(target_atoms)}I", *target_atoms)
                            props.pop((requestor, prop), None)
                            props[(requestor, prop)] = (atoms["ATOM"], 32, val)
                            out_prop = prop
                        while len(props) > MAX_STORED_PROPERTIES:
                            oldest_key = next(iter(props))
                            props.pop(oldest_key, None)

                    ev = (
                        struct.pack("<BBHIIIII", 31, 0, seq, ts, requestor, selection, target, out_prop)
                        + (b"\x00" * 8)
                    )
                    conn.sendall(ev)
                elif op == 20:
                    # GetProperty
                    if len(payload) < 20:
                        break
                    win, prop, _, long_off, long_len = struct.unpack("<IIIII", payload[:20])
                    prop_val = props.get((win, prop))
                    from_shared = False
                    if prop_val is None:
                        with self._owners_lock:
                            prop_val = self._shared_props.get((win, prop))
                        from_shared = prop_val is not None
                    if prop_val is None:
                        reply = struct.pack("<BBHIIII", 1, 0, seq, 0, 0, 0, 0) + (b"\x00" * 12)
                        conn.sendall(reply)
                        continue
                    t_atom, fmt, val = prop_val
                    start = min(len(val), long_off * 4)
                    max_read = long_len * 4
                    end = min(len(val), start + max_read)
                    slice_val = val[start:end]
                    rem = max(0, len(val) - end)
                    padded = slice_val + (b"\x00" * _pad4(len(slice_val)))
                    n_items = len(slice_val) // (fmt // 8) if fmt else 0
                    reply = (
                        struct.pack("<BBHIIII", 1, fmt, seq, len(padded) // 4, t_atom, rem, n_items)
                        + (b"\x00" * 12)
                        + padded
                    )
                    conn.sendall(reply)
                    if data1 and rem == 0:
                        if from_shared:
                            with self._owners_lock:
                                self._shared_props.pop((win, prop), None)
                        else:
                            props.pop((win, prop), None)
                else:
                    # Reject all other opcodes with X11 BadRequest (error_code = 1)
                    err = struct.pack("<BBHIHB", 0, 1, seq, 0, 0, op) + (b"\x00" * 21)
                    conn.sendall(err)
        except OSError:
            pass
        finally:
            with self._owners_lock:
                for k in [k for k, v in self._selection_owners.items() if v[0] is conn]:
                    self._selection_owners.pop(k, None)
                for w in [w for w, c in self._window_conns.items() if c is conn]:
                    self._window_conns.pop(w, None)
            try:
                conn.close()
            except OSError:
                pass


def _make_file_image_provider(file_path: str) -> Callable[[], Optional[bytes]]:
    def _read() -> Optional[bytes]:
        try:
            with open(file_path, "rb") as f:
                data = f.read(DEFAULT_MAX_BYTES + 1)
            if len(data) <= DEFAULT_MAX_BYTES and data.startswith(PNG_MAGIC):
                return data
        except OSError:
            pass
        return None

    return _read


def main() -> int:
    if len(sys.argv) < 3:
        sys.stderr.write("Usage: clipboard_x11.py <bind_ip> <port> [--allow-text] [--test-png <path>]\n")
        return 2

    bind_ip = sys.argv[1]
    port = int(sys.argv[2])
    allow_text = False
    provider: Callable[[], Optional[bytes]] = read_host_clipboard_png
    idx = 3
    while idx < len(sys.argv):
        if sys.argv[idx] == "--allow-text":
            allow_text = True
            idx += 1
        elif sys.argv[idx] == "--test-png" and idx + 1 < len(sys.argv):
            provider = _make_file_image_provider(sys.argv[idx + 1])
            idx += 2
        else:
            idx += 1
    srv = X11ClipboardServer(bind_ip, port, image_provider=provider, allow_text=allow_text)
    srv.start()

    stop_event = threading.Event()

    def _on_signal(_signum, _frame):
        stop_event.set()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    sys.stdout.write(f"READY {bind_ip}:{srv.display_num}\n")
    sys.stdout.flush()

    stop_event.wait()
    srv.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
