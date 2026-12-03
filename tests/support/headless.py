"""A headless Chromium driven over the DevTools protocol, standard library only (D114).

The dashboard's page draws its payloads in the browser, so its render test needs a real one: this starts Chrome or
Edge headless with a throwaway profile, speaks the DevTools protocol over a minimal WebSocket client, and collects
every console error and uncaught exception the page raises. `find_browser` returns None where none is installed;
the test then skips.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

CANDIDATES = (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
NAMES = ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge")


def find_browser() -> str | None:
    """A Chromium executable: env AHSYNC_BROWSER, a usual install path, or one on PATH.

    Returns:
        Its path, or None when none is found.
    """
    forced = os.environ.get("AHSYNC_BROWSER")
    if forced:
        return forced if Path(forced).exists() else None
    for path in CANDIDATES:
        if Path(path).exists():
            return path
    return next((found for name in NAMES if (found := shutil.which(name))), None)


class Browser:
    """One headless browser with one page, driven over the DevTools protocol (use as a context manager)."""

    def __init__(self, executable: str, timeout_s: float = 30.0) -> None:
        """Start the browser on about:blank and attach to its page.

        Args:
            executable: The Chromium executable.
            timeout_s: How long to wait for the browser and for each reply, in seconds.

        Raises:
            TimeoutError: The browser did not open its DevTools port in time.
        """
        self.timeout_s = timeout_s
        self.profile = tempfile.mkdtemp(prefix="ahsync-headless-")
        self.proc = subprocess.Popen([executable, "--headless=new", "--disable-gpu", "--no-first-run",
                                      "--no-default-browser-check", "--remote-debugging-port=0",
                                      f"--user-data-dir={self.profile}", "--window-size=1400,1000", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port = self._port()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=timeout_s) as reply:
            page = next(t for t in json.loads(reply.read()) if t["type"] == "page")
        self.sock = _connect(page["webSocketDebuggerUrl"], timeout_s)
        self.next_id = 0
        self.errors: list[str] = []                 # script errors: uncaught exceptions, console.error
        self.network: list[str] = []                # failed requests, with their URLs
        for domain in ("Page", "Runtime", "Log"):
            self.call(f"{domain}.enable")

    def _port(self) -> int:
        """The DevTools port the browser wrote into its profile.

        Returns:
            The port.

        Raises:
            TimeoutError: Not written in time.
        """
        marker = Path(self.profile) / "DevToolsActivePort"
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            try:                                   # on Windows the browser holds the file locked while writing it
                lines = marker.read_text().splitlines()
            except OSError:
                lines = []
            if len(lines) >= 2 and lines[0].strip().isdigit():   # complete: the port, then the browser's path
                return int(lines[0])
            time.sleep(0.05)
        raise TimeoutError("the browser did not open its DevTools port")

    def __enter__(self) -> "Browser":
        """Returns: the browser."""
        return self

    def __exit__(self, *_exc) -> None:
        """Close the connection, stop the browser and remove its profile."""
        try:
            self.sock.close()
        finally:
            self.proc.kill()
            self.proc.wait(timeout=self.timeout_s)
            shutil.rmtree(self.profile, ignore_errors=True)

    def call(self, method: str, params: dict | None = None) -> dict:
        """Send one command and wait for its reply, recording the console errors that arrive meanwhile.

        Args:
            method: A DevTools method, e.g. "Runtime.evaluate".
            params: Its parameters.

        Returns:
            Its result.

        Raises:
            RuntimeError: The browser answered with an error.
        """
        self.next_id += 1
        _send(self.sock, json.dumps({"id": self.next_id, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(_receive(self.sock))
            if msg.get("id") == self.next_id:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})
            self._note(msg)

    def _note(self, msg: dict) -> None:
        """Record an event that reports an error.

        Args:
            msg: A DevTools event.
        """
        method, params = msg.get("method"), msg.get("params", {})
        if method == "Runtime.exceptionThrown":
            details = params["exceptionDetails"]
            self.errors.append(details.get("exception", {}).get("description") or details.get("text", "exception"))
        elif method == "Runtime.consoleAPICalled" and params.get("type") in ("error", "assert"):
            self.errors.append(" ".join(str(a.get("value", a.get("description", ""))) for a in params.get("args", [])))
        elif method == "Log.entryAdded" and params["entry"].get("level") == "error":
            entry = params["entry"]
            text = f"{entry.get('text', 'log error')} {entry.get('url', '')}".strip()
            (self.network if entry.get("source") == "network" else self.errors).append(text)

    def evaluate(self, expression: str):
        """Run JavaScript in the page and return its value (awaiting a promise).

        Args:
            expression: The expression.

        Returns:
            Its value, as JSON gives it.

        Raises:
            RuntimeError: It threw.
        """
        result = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"].get("text", "evaluate failed"))
        return result["result"].get("value")

    def goto(self, url: str) -> None:
        """Load a page afresh, even when only its #fragment differs from the one shown.

        Args:
            url: Where.
        """
        self.evaluate("window.__ahsyncOld = true")
        self.call("Page.navigate", {"url": url})
        if self.evaluate("window.__ahsyncOld === true"):      # a same-document (#fragment) navigation: reload
            self.call("Page.reload", {"ignoreCache": True})
        self.wait_for("document.readyState === 'complete' && window.__ahsyncOld === undefined")

    def wait_for(self, condition: str) -> None:
        """Wait until a JavaScript condition holds.

        Args:
            condition: An expression that becomes truthy.

        Raises:
            TimeoutError: It did not within the timeout.
        """
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            if self.evaluate(f"!!({condition})"):
                return
            time.sleep(0.05)
        raise TimeoutError(f"never true: {condition}")


def _connect(ws_url: str, timeout_s: float) -> socket.socket:
    """Open a WebSocket to the browser (RFC 6455's client handshake).

    Args:
        ws_url: "ws://127.0.0.1:port/devtools/page/…".
        timeout_s: Socket timeout, seconds.

    Returns:
        The connected socket.

    Raises:
        ConnectionError: The browser refused the upgrade.
    """
    rest = ws_url.removeprefix("ws://")
    host_port, path = rest.split("/", 1)
    host, port = host_port.rsplit(":", 1)
    sock = socket.create_connection((host, int(port)), timeout=timeout_s)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall((f"GET /{path} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    head = b""
    while b"\r\n\r\n" not in head:
        head += sock.recv(1)
    if b" 101 " not in head.split(b"\r\n", 1)[0]:
        raise ConnectionError(head.decode(errors="replace"))
    return sock


def _send(sock: socket.socket, text: str) -> None:
    """Send one masked text frame.

    Args:
        sock: The WebSocket.
        text: The message.
    """
    data, mask = text.encode(), os.urandom(4)
    n = len(data)
    head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else
                            bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else
                            bytes([0x80 | 127]) + struct.pack(">Q", n))
    sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))


def _exactly(sock: socket.socket, n: int) -> bytes:
    """Read exactly n bytes.

    Args:
        sock: The WebSocket.
        n: Bytes.

    Returns:
        The bytes.

    Raises:
        ConnectionError: The browser closed the connection.
    """
    out = b""
    while len(out) < n:
        chunk = sock.recv(n - len(out))
        if not chunk:
            raise ConnectionError("the browser closed the connection")
        out += chunk
    return out


def _receive(sock: socket.socket) -> str:
    """Read one whole message, joining its fragments (the browser's frames are not masked).

    Args:
        sock: The WebSocket.

    Returns:
        The message text.
    """
    parts = []
    while True:
        first, second = _exactly(sock, 2)
        n = second & 0x7F
        if n == 126:
            n = struct.unpack(">H", _exactly(sock, 2))[0]
        elif n == 127:
            n = struct.unpack(">Q", _exactly(sock, 8))[0]
        payload = _exactly(sock, n)
        if first & 0x0F in (0x1, 0x0):
            parts.append(payload)
            if first & 0x80:
                return b"".join(parts).decode()
