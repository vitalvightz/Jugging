"""Is this machine's network up? DNS + a bare TCP connect to port 443, no HTTP, no account data.

Used to tell "our connection is down" (wait and retry, no shared halt) apart from
"Instagram is refusing us" (counts toward the existing 3-strike halt).
"""
import socket

HOSTS = (("www.instagram.com", 443), ("i.instagram.com", 443), ("api.notion.com", 443))


def online(hosts=HOSTS, timeout=5.0):
    """True when at least one host accepts a TCP connection."""
    for host, port in hosts:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def backoff_seconds(offline_streak):
    """1, 2, 4, 8, then every 15 minutes."""
    return min(60 * 2 ** max(offline_streak - 1, 0), 900)


def egress_ip(url, timeout=10):
    """The public IP this machine's traffic leaves from, per a neutral echo endpoint (plain text)."""
    import urllib.request
    with urllib.request.urlopen(url, timeout=timeout) as response:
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
