"""The browser's only way out: a small proxy that connects to public web servers and nothing else.

It looks up each name itself and connects to the address it checked, so a name cannot change to a private address in between.
"""

import socket
from ipaddress import IPv4Address, ip_address, ip_network
from threading import Lock, Thread
from urllib.parse import urlsplit

PORTS = (80, 443)
MAX_BYTES = 150 * 1024 * 1024
UPLOAD_HOST = "upload.pagekit.invalid"  # .invalid never exists on the internet, so the gate itself answers for it.
_NAT64 = ip_network("64:ff9b::/96")
_REFUSED = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"


def is_public(text: str) -> bool:
    address = ip_address(text.split("%")[0])
    if address.version == 6:
        # These carry an IPv4 address inside, which is where they lead to.
        inside = address.ipv4_mapped or address.sixtofour or (address.teredo or (None, None))[1]
        if address in _NAT64:
            inside = IPv4Address(int(address) & 0xFFFFFFFF)
        if inside:
            return is_public(str(inside))
    return address.is_global and not address.is_multicast and not address.is_reserved


def connect(host: str, port: int) -> socket.socket:
    if port not in PORTS:
        raise OSError("port")
    places = [found[4][0] for found in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not places or not all(map(is_public, places)):
        raise OSError("not public")
    for place in places:
        try:
            return socket.create_connection((place, port), 10)
        except OSError:
            continue
    raise OSError("no answer")


class Gate:
    """`upload` is the visitor's own HTML file, served to the browser as a web page: it never gets to open files."""

    def __init__(self, upload: bytes | None = None):
        self.upload = upload
        self.left = MAX_BYTES
        self.lock = Lock()
        self.sockets: set[socket.socket] = set()
        self.closed = False
        self.door = socket.create_server(("127.0.0.1", 0))
        self.port = self.door.getsockname()[1]
        Thread(target=self._listen, daemon=True).start()

    def _keep(self, link: socket.socket) -> None:
        with self.lock:
            if self.closed:
                link.close()
                raise OSError("closed")
            self.sockets.add(link)

    def _drop(self, link: socket.socket) -> None:
        with self.lock:
            self.sockets.discard(link)
        link.close()

    def _listen(self) -> None:
        while True:
            try:
                link, _ = self.door.accept()
                self._keep(link)
            except OSError:
                return
            Thread(target=self._serve, args=(link,), daemon=True).start()

    def _serve(self, browser: socket.socket) -> None:
        site = None
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                data = browser.recv(65536)
                if not data or len(head) > 256 * 1024:
                    return
                head += data
            line, rest = head.split(b"\r\n", 1)
            method, target, version = line.decode("latin-1").split(" ")
            parts = urlsplit(f"//{target}" if method == "CONNECT" else target)
            host, port = parts.hostname or "", parts.port or 80
            if host == UPLOAD_HOST:
                browser.sendall(self._own_answer(method, parts.path))
                return
            try:
                site = connect(host, port)
            except (OSError, UnicodeError, ValueError):
                browser.sendall(_REFUSED)
                return
            site.settimeout(None)
            self._keep(site)
            if method == "CONNECT":
                browser.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
                if early := rest.split(b"\r\n\r\n", 1)[1]:
                    site.sendall(early)
            else:
                # One request for each connection: the next one may be for another server.
                headers = b"\r\n".join(header for header in rest.split(b"\r\n") if not header.lower().startswith((b"proxy-", b"connection:")))
                path = target.split("/", 3)[3] if target.count("/") > 2 else ""
                site.sendall(f"{method} /{path} {version}\r\nConnection: close\r\n".encode("latin-1") + headers)
            Thread(target=self._pass_on, args=(browser, site), daemon=True).start()
            self._pass_on(site, browser)
        except (OSError, ValueError):
            pass
        finally:
            self._drop(browser)
            if site:
                self._drop(site)

    def _own_answer(self, method: str, path: str) -> bytes:
        if self.upload is None or method != "GET" or path != "/":
            return b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        try:
            self.upload.decode("utf-8")
            charset = "; charset=utf-8"
        except UnicodeDecodeError:
            charset = ""  # The browser finds out, as it would for the file itself.
        return f"HTTP/1.1 200 OK\r\nContent-Type: text/html{charset}\r\nContent-Length: {len(self.upload)}\r\nConnection: close\r\n\r\n".encode() + self.upload

    def _pass_on(self, source: socket.socket, target: socket.socket) -> None:
        try:
            while data := source.recv(65536):
                with self.lock:
                    self.left -= len(data)
                    if self.left < 0:
                        break
                target.sendall(data)
        except OSError:
            pass
        for link in (source, target):
            try:
                link.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self) -> None:
        with self.lock:
            self.closed = True
            links = [self.door, *self.sockets]
        for link in links:
            try:
                link.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            link.close()
