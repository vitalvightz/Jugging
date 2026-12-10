"""Free sources: OpenStreetMap gyms, gym websites (robots.txt respected) and Instagram's Graph API."""
import json
import os
import re
import time
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

NOT_PROFILES = {"p", "reel", "reels", "stories", "explore", "tv", "direct", "accounts", "about", "legal",
                "developer", "share", "sharer", "web", "privacy", "help"}
HANDLE = re.compile(r"^[a-z0-9._]{1,30}$")


def handle_from_url(url):
    """Instagram profile URL -> lowercase handle, or None. Same rules as the sync worker."""
    parts = urlsplit((url or "").strip())
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if host not in ("instagram.com", "instagr.am"):
        return None
    slug = unquote(parts.path).strip("/").split("/", 1)[0].lower()
    return slug if slug and slug not in NOT_PROFILES and HANDLE.match(slug) else None


class _Text(HTMLParser):
    """Visible text. Instagram links become ' [instagram:@handle] ' in place, so a quote can tie a name to a handle."""

    SKIP = {"script", "style", "noscript", "svg", "head", "template"}

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.out, self.links, self.handles, self.skip = base, [], [], [], 0
        self.in_insta_link = False  # an Instagram link's own text ("IG", an icon) is dropped

    BLOCK = {"p", "div", "li", "br", "tr", "td", "h1", "h2", "h3", "h4", "h5", "section", "article", "header",
             "footer", "nav", "ul", "ol", "table"}

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        if tag in self.BLOCK:
            self.out.append("\n")
        href = dict(attrs).get("href") if tag == "a" else None
        if href:
            url = urljoin(self.base, href)
            handle = handle_from_url(url)
            if handle:
                self.handles.append(handle)
                self.out.append(f" [instagram:@{handle}] ")
                self.in_insta_link = True
            else:
                self.links.append(url)

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag == "a":
            self.in_insta_link = False

    def handle_data(self, data):
        if not self.skip and not self.in_insta_link:
            self.out.append(data)


def squash(text):
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\s*\n\s*", "\n", text)).strip()


class Web:
    """Polite fetching: robots.txt, one request per host per second, size and time limits. Tests pass `get`."""

    def __init__(self, config, get=None):
        self.config, self.ua = config, config["web"]["user_agent"]
        self.get = get or self._get
        self.robots, self.last = {}, {}

    def _get(self, url, data=None, limit=600_000):
        req = Request(url, data=data, headers={"User-Agent": self.ua, "Accept-Language": "en"})
        with urlopen(req, timeout=20 if data is None else 75) as response:  # POST = Overpass (60 s query)
            kind = response.headers.get("Content-Type", "")
            return response.read(limit).decode(response.headers.get_content_charset() or "utf-8", "replace"), kind

    def allowed(self, url):
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        if root not in self.robots:
            rp = RobotFileParser()
            try:
                body, _ = self.get(root + "/robots.txt", limit=200_000)
                rp.parse(body.splitlines())
            except HTTPError as exc:
                rp.parse([] if exc.code in (404, 410) else ["User-agent: *", "Disallow: /"])
            except (URLError, OSError, ValueError):
                rp.parse(["User-agent: *", "Disallow: /"])
            self.robots[root] = rp
        return self.robots[root].can_fetch(self.ua, url)

    def page(self, url):
        """Return {url, text, handles, links} or None if not allowed or unreachable."""
        if not url.startswith(("http://", "https://")) or not self.allowed(url):
            return None
        host = urlsplit(url).netloc
        wait = 1.0 - (time.monotonic() - self.last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        self.last[host] = time.monotonic()
        try:
            body, kind = self.get(url)
        except (HTTPError, URLError, OSError, ValueError):
            return None
        if "html" not in kind and "<html" not in body[:500].lower():
            return None
        parser = _Text(url)
        parser.feed(body)
        text = squash("".join(parser.out))[: self.config["web"]["max_chars_per_page"]]
        return {"url": url, "text": text, "handles": list(dict.fromkeys(parser.handles)), "links": parser.links}

    def site(self, url):
        """Home page plus the most relevant same-site pages (team, coaches, fighters, results...)."""
        home = self.page(url)
        if not home:
            return []
        pages, host = [home], urlsplit(home["url"]).netloc
        words = self.config["web"]["link_words"]
        extra = [u.split("#")[0] for u in home["links"]
                 if urlsplit(u).netloc == host and any(w in u.lower() for w in words)]
        for link in list(dict.fromkeys(extra))[: self.config["web"]["max_pages_per_site"] - 1]:
            if link != home["url"] and (p := self.page(link)):
                pages.append(p)
        return pages

    def osm_gyms(self, lat, lon):
        """Combat gyms near a point from OpenStreetMap (ODbL), with website and/or Instagram tags."""
        c = self.config["osm"]
        sports = "|".join(c["sports"])
        query = (f'[out:json][timeout:60];nwr(around:{c["radius_m"]},{lat},{lon})["sport"~"{sports}"];'
                 "out tags center;")
        body, error = None, None
        for endpoint in c["endpoints"]:  # public mirrors, tried in order
            try:
                body, _ = self.get(endpoint, data=urlencode({"data": query}).encode())
                json.loads(body)
                break
            except (OSError, ValueError) as exc:
                body, error = None, exc
        if body is None:
            raise OSError(f"all Overpass endpoints failed: {error!r}")
        gyms = []
        for el in json.loads(body).get("elements", []):
            tags = el.get("tags", {})
            website = tags.get("website") or tags.get("contact:website") or tags.get("url")
            insta = (tags.get("contact:instagram") or tags.get("instagram") or "").strip()
            bare = insta.lstrip("@").lower()
            handle = handle_from_url(insta) or (bare if HANDLE.match(bare) else None)
            if website and not website.startswith(("http://", "https://")):
                website = "https://" + website.lstrip("/")
            if not (website or handle) or not tags.get("name"):
                continue
            gyms.append({"osm": f'{el["type"]}/{el["id"]}', "name": tags["name"], "website": website,
                         "handle": handle, "sport": tags.get("sport"), "city": tags.get("addr:city")})
        return gyms


class InstagramGraph:
    """Business Discovery: public data of professional accounts through Meta's supported Graph API (free).
    Needs IG_GRAPH_TOKEN and IG_USER_ID (the UNLXCK professional account). Without them it returns None."""

    FIELDS = ("business_discovery.username({u}){{username,name,biography,website,followers_count,media_count,"
              "media.limit(12){{timestamp,caption,permalink}}}}")

    def __init__(self, get=None, token=None, user_id=None, version="v21.0"):
        self.token = token if token is not None else os.environ.get("IG_GRAPH_TOKEN", "")
        self.user_id = user_id if user_id is not None else os.environ.get("IG_USER_ID", "")
        self.version, self.calls = version, 0
        self.get = get or (lambda url: json.load(urlopen(url, timeout=20)))

    @property
    def enabled(self):
        return bool(self.token and self.user_id)

    def profile(self, handle):
        if not self.enabled:
            return None
        url = (f"https://graph.facebook.com/{self.version}/{self.user_id}?fields="
               f"{quote(self.FIELDS.format(u=handle), safe='{}(),.')}&access_token={self.token}")
        self.calls += 1
        try:
            data = self.get(url).get("business_discovery")
        except (HTTPError, URLError, OSError, ValueError):
            return None  # personal account, missing, or rate limited: no data, not a disqualification
        if not data:
            return None
        posts = (data.get("media") or {}).get("data") or []
        lines = [f"Instagram @{data.get('username')}: {data.get('name') or ''}",
                 f"Bio: {data.get('biography') or ''}", f"Website: {data.get('website') or ''}",
                 f"Followers: {data.get('followers_count')}"]
        lines += [f"Post {p.get('timestamp', '')[:10]}: {(p.get('caption') or '')[:300]}" for p in posts]
        return {"url": f"https://www.instagram.com/{handle}/", "text": squash("\n".join(lines)),
                "handles": [handle], "links": [], "followers": data.get("followers_count"),
                "last_post": max((p.get("timestamp", "")[:10] for p in posts), default=None)}
