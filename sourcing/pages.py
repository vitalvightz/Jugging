"""Read a bounded public HTTPS page. Never forward credentials or follow redirects."""
import http.client
import ipaddress
import re
import socket
import ssl
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit


class PublicText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.hidden = True
        if tag == "a" and not self.hidden:
            href = dict(attrs).get("href") or ""
            if re.match(r"mailto:|https://(?:www\.)?(?:instagram\.com/|linkedin\.com/in/)", href, re.I):
                self.parts.append(href.split("?")[0].removeprefix("mailto:"))

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def read_page(url):
    u = urlsplit(url)
    host = u.hostname or ""
    if (u.scheme != "https" or u.port not in (443, None) or u.username is not None
            or not re.fullmatch(r"[a-z0-9.-]+", host) or "." not in host
            or re.search(r"(^|\.)(linkedin|instagram|facebook|x|tiktok)\.com\.?$", host)):
        return ""
    # Pin the checked IPv4 address. Verify TLS against the original hostname.
    ip = socket.gethostbyname(host)
    if not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast:
        return ""
    path = quote(u.path or "/", safe="/%:@-._~") + ("?" + quote(u.query, safe="=&%+") if u.query else "")
    with socket.create_connection((ip, 443), timeout=8) as sock:
        with ssl.create_default_context().wrap_socket(sock, server_hostname=host) as tls:
            tls.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: UnlxckResearch/1.0\r\nConnection: close\r\n\r\n".encode())
            with http.client.HTTPResponse(tls) as response:
                response.begin()
                if response.status != 200 or response.headers.get_content_type() != "text/html":
                    return ""
                html = response.read(750_000).decode("utf-8", "replace")
    parser = PublicText()
    parser.feed(html)
    return " ".join(" ".join(parser.parts).split())[:50000]
