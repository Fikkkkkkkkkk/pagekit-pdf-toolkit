"""Chrome without a window, in a private profile, for one web page. PageKit steers it over its debugging connection."""

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

from ...shared.office.office import KEEPER

NAMES = ("chrome-headless-shell", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")
PLACES = (*(os.path.join(os.environ.get(folder, ""), r"Google\Chrome\Application\chrome.exe") for folder in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")),
          "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


class BrowserError(Exception):
    """The browser refused a command, or ended."""


def find_browser() -> str | None:
    return next(filter(None, map(shutil.which, NAMES)), None) or next((place for place in PLACES if os.path.isfile(place)), None)


class Browser:
    """`check` is called all the time and stops the work by raising an error."""

    def __init__(self, program: str, folder: Path, proxy_port: int, check):
        self.check, self.number, self.buffer, self.link, self.session = check, 0, b"", None, None
        profile = folder / "profile"
        profile.mkdir()
        self.process = subprocess.Popen(
            [sys.executable, "-I", str(KEEPER), program, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}",
             # Everything goes through the gate, this computer's own addresses too, and nothing goes around it.
             f"--proxy-server=127.0.0.1:{proxy_port}", "--proxy-bypass-list=<-loopback>", "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
             "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-quic",
             "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-background-networking", "--disable-component-update", "--disable-sync", "--mute-audio", "--hide-scrollbars", "about:blank"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=folder,
            env={**os.environ, "TMP": str(folder), "TEMP": str(folder), "TMPDIR": str(folder)},
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            self._connect(profile / "DevToolsActivePort")
            target = self.call("Target.createTarget", url="about:blank")["targetId"]
            self.session = self.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
            self.call("Page.enable")
        except BaseException:
            self.close()
            raise

    def _connect(self, note: Path) -> None:
        while True:
            self.check()
            if self.process.poll() is not None:
                raise BrowserError("ended")
            try:
                port, path = note.read_text().split("\n")[:2]
                break
            except (OSError, ValueError):
                time.sleep(0.05)
        self.link = socket.create_connection(("127.0.0.1", int(port)), 10)
        self.link.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
        self.link.settimeout(0.2)
        while b"\r\n\r\n" not in self.buffer:
            self._receive()
        self.buffer = self.buffer.split(b"\r\n\r\n", 1)[1]

    def _receive(self) -> None:
        self.check()
        try:
            data = self.link.recv(1 << 20)
        except TimeoutError:
            return
        except OSError as exc:
            raise BrowserError("ended") from exc
        if not data:
            raise BrowserError("ended")
        self.buffer += data

    def _take(self, count: int) -> bytes:
        parts = [self.buffer]
        have = len(self.buffer)
        while have < count:
            self.buffer = b""
            self._receive()
            parts.append(self.buffer)
            have += len(self.buffer)
        data = b"".join(parts)
        self.buffer = data[count:]
        return data[:count]

    def _message(self) -> dict:
        text = b""
        while True:
            first, second = self._take(2)
            size = second & 127
            if size > 125:
                size = struct.unpack(">H", self._take(2))[0] if size == 126 else struct.unpack(">Q", self._take(8))[0]
            data = self._take(size)
            if first & 15 == 8:
                raise BrowserError("ended")
            if first & 15 < 3:
                text += data
                if first & 128:
                    return json.loads(text)

    def _send(self, method: str, params: dict) -> int:
        self.number += 1
        data = json.dumps({"id": self.number, "method": method, "params": params, **({"sessionId": self.session} if self.session else {})}).encode()
        # The protocol wants a mask on what a client sends. Zeros are a valid one, and this never leaves the computer.
        size = bytes([128 | len(data)]) if len(data) < 126 else bytes([254]) + struct.pack(">H", len(data)) if len(data) < 65536 else bytes([255]) + struct.pack(">Q", len(data))
        try:
            self.link.sendall(b"\x81" + size + bytes(4) + data)
        except OSError as exc:
            raise BrowserError("ended") from exc
        return self.number

    def call(self, method: str, **params) -> dict:
        number = self._send(method, params)
        while True:
            answer = self._message()
            if answer.get("method") == "Page.javascriptDialogOpening":  # The page waits for an answer.
                self._send("Page.handleJavaScriptDialog", {"accept": False})
            if answer.get("id") == number:
                if "error" in answer:
                    raise BrowserError("refused")
                return answer["result"]

    def run(self, script: str):
        answer = self.call("Runtime.evaluate", expression=script, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in answer:
            raise BrowserError("script")
        return answer["result"].get("value")

    def close(self) -> None:
        if self.link:
            self.link.close()
        self.process.stdin.close()
        self.process.wait()
