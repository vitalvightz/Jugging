"""Is the sender's route out up? No HTTP to Instagram, no account data.

Used to tell "our connection is down" (wait and retry, no shared halt) apart from
"Instagram is refusing us" (counts toward the existing 3-strike halt).

OUTREACH_PROXY (e.g. http://egress:8888) is the one route out when set: the browser, this
probe and the egress-IP check all use it, and compose gives the sender no other route, so a
down proxy or exit node means offline (fail closed), never traffic from the VPS's own IP.
"""
import os
import socket
from urllib.parse import urlsplit


def proxy():
    return os.environ.get("OUTREACH_PROXY", "").strip()

HOSTS = (("www.instagram.com", 443), ("i.instagram.com", 443), ("api.notion.com", 443))


def online(hosts=HOSTS, timeout=5.0):
    """True when at least one host accepts a TCP connection (through the proxy when set)."""
    if proxy():
        return any(via_proxy(proxy(), host, port, timeout) for host, port in hosts)
    for host, port in hosts:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def via_proxy(url, host, port, timeout=5.0):
    """HTTP CONNECT host:port through the proxy; True on a 200. Opens a tunnel, sends nothing in it."""
    parts = urlsplit(url)
    try:
        with socket.create_connection((parts.hostname, parts.port or 8080), timeout=timeout) as conn:
            conn.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
            status = conn.recv(64).decode("latin-1", "replace")
        return status.startswith("HTTP/") and status.split(" ", 2)[1:2] == ["200"]
    except (OSError, IndexError):
        return False


def backoff_seconds(offline_streak):
    """1, 2, 4, 8, then every 15 minutes."""
    return min(60 * 2 ** max(offline_streak - 1, 0), 900)


def egress_ip(url, timeout=10):
    """The public IP this machine's traffic leaves from, per a neutral echo endpoint (plain text)."""
    import urllib.request
    route = {"http": proxy(), "https": proxy()} if proxy() else {}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(route))  # same route as the browser
    with opener.open(url, timeout=timeout) as response:
        return response.read(64).decode("ascii", "replace").strip()


class Network:
    """online() plus a neutral egress-IP check, re-run hourly and after every offline spell.

    The egress IP may change at any time (dynamic IPs): changes are logged, never fatal.
    `blocked` lists IPs that must never be the egress (e.g. the VPS's own IP once DMs go
    through a home exit node). With `blocked` set, an unknown egress also counts as offline:
    fail closed. With it empty, a failed echo lookup does not stop the sender.
    """

    def __init__(self, url, blocked=(), recheck=3600, probe=online, fetch=egress_ip, clock=None, log=print):
        import time
        self.url, self.blocked, self.recheck = url, set(blocked), recheck
        self.probe, self.fetch, self.clock, self.log = probe, fetch, clock or time.monotonic, log
        self.ip, self.checked_at = None, None

    def __call__(self):
        if self.blocked and not proxy():
            self.log("blocked_egress is set but OUTREACH_PROXY is not: refusing to run (fail closed)")
            return False
        if not self.probe():
            self.checked_at = None  # look again once the connection is back
            return False
        if self.url and (self.checked_at is None or self.clock() - self.checked_at >= self.recheck):
            try:
                ip = self.fetch(self.url)
            except Exception as error:  # echo endpoint down: unknown egress
                self.log(f"egress check failed: {type(error).__name__}")
                ip = None
            if ip and ip != self.ip:
                self.log(f"egress IP {self.ip or 'unknown'} -> {ip}")
            self.ip, self.checked_at = ip, self.clock()
        if self.blocked and (self.ip is None or self.ip in self.blocked):
            self.log(f"egress {self.ip or 'unknown'} is not allowed; treating as offline")
            return False
        return True
