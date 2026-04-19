"""Minimal TCP + length-prefixed JSON for two-player LAN sessions (host + one client)."""

from __future__ import annotations

import json
import queue
import socket
import struct
import threading
from typing import Any

DEFAULT_PORT = 37000
PROTOCOL_VERSION = 1
_MAX_FRAME = 2_000_000


def encode_msg(obj: dict[str, Any]) -> bytes:
    body = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    if len(body) > _MAX_FRAME:
        raise ValueError("frame too large")
    return struct.pack("!I", len(body)) + body


def feed_buffer(buf: bytearray, chunk: bytes) -> list[dict[str, Any]]:
    buf.extend(chunk)
    out: list[dict[str, Any]] = []
    while len(buf) >= 4:
        (n,) = struct.unpack("!I", buf[:4])
        if n > _MAX_FRAME:
            buf.clear()
            return out
        if len(buf) < 4 + n:
            break
        raw = bytes(buf[4 : 4 + n])
        del buf[: 4 + n]
        try:
            out.append(json.loads(raw.decode("utf-8")))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
    return out


def guess_lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class LanHost:
    """Listen server: one client, threaded recv, main-thread send."""

    def __init__(self, port: int = DEFAULT_PORT) -> None:
        self.port = port
        self._listen = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listen.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listen.bind(("0.0.0.0", port))
        self._listen.listen(1)
        self._listen.setblocking(False)
        self._sock: socket.socket | None = None
        self._rx: queue.Queue[dict[str, Any]] = queue.Queue()
        self._buf = bytearray()
        self._send_lock = threading.Lock()
        self._recv_thread: threading.Thread | None = None

    def close(self) -> None:
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        try:
            self._listen.close()
        except OSError:
            pass

    def poll_accept(self) -> bool:
        if self._sock is not None:
            return True
        try:
            conn, _addr = self._listen.accept()
        except BlockingIOError:
            return False
        conn.setblocking(True)
        self._sock = conn
        self._recv_thread = threading.Thread(target=self._recv_loop, daemon=True)
        self._recv_thread.start()
        return True

    def is_connected(self) -> bool:
        return self._sock is not None

    def _recv_loop(self) -> None:
        assert self._sock is not None
        try:
            while True:
                chunk = self._sock.recv(65536)
                if not chunk:
                    break
                for msg in feed_buffer(self._buf, chunk):
                    self._rx.put(msg)
        except OSError:
            pass
        finally:
            self._rx.put({"type": "_disconnect"})

    def poll_incoming(self) -> list[dict[str, Any]]:
        msgs: list[dict[str, Any]] = []
        while True:
            try:
                msgs.append(self._rx.get_nowait())
            except queue.Empty:
                break
        return msgs

    def send(self, obj: dict[str, Any]) -> None:
        if self._sock is None:
            return
        data = encode_msg(obj)
        with self._send_lock:
            try:
                self._sock.sendall(data)
            except OSError:
                pass


class LanClient:
    """Outgoing connect; threaded recv."""

    def __init__(self) -> None:
        self._sock: socket.socket | None = None
        self._rx: queue.Queue[dict[str, Any]] = queue.Queue()
        self._buf = bytearray()
        self._send_lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def close(self) -> None:
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def connect_blocking(self, host: str, port: int = DEFAULT_PORT, timeout: float = 10.0) -> None:
        self.close()
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((host, port))
        s.setblocking(True)
        self._sock = s
        self._thread = threading.Thread(target=self._recv_loop, daemon=True)
        self._thread.start()

    def _recv_loop(self) -> None:
        assert self._sock is not None
        try:
            while True:
                chunk = self._sock.recv(65536)
                if not chunk:
                    break
                for msg in feed_buffer(self._buf, chunk):
                    self._rx.put(msg)
        except OSError:
            pass
        finally:
            self._rx.put({"type": "_disconnect"})

    def poll_incoming(self) -> list[dict[str, Any]]:
        msgs: list[dict[str, Any]] = []
        while True:
            try:
                msgs.append(self._rx.get_nowait())
            except queue.Empty:
                break
        return msgs

    def send(self, obj: dict[str, Any]) -> None:
        if self._sock is None:
            return
        data = encode_msg(obj)
        with self._send_lock:
            try:
                self._sock.sendall(data)
            except OSError:
                pass

    def is_connected(self) -> bool:
        return self._sock is not None
