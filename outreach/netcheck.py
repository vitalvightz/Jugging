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
