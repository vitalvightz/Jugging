"""Instagram data, supported routes only.

- candidates(): profiles the existing discovery service already stored (its athletes.db, opened read-only).
- Graph.profile(): Meta's official Business Discovery API for recent posts of professional accounts (free).
  Needs IG_GRAPH_TOKEN and IG_USER_ID; without them, or for personal accounts, it returns None.
No Instagram login, session or scraping happens here.
"""
import json
from itertools import zip_longest
import os
import re
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import urlopen

from .distribution import PROGRAMME, COUNT, PARTNER_ROLES, SIGNALS, outside_focus

SPECIALIST = re.compile(
    r"\b(?:strength (?:and|&) conditioning|s\s*&\s*c|performance (?:consultant|lead|manager)|"
    r"head of performance|technical director|national selector|coach developer|fight(?:er)? manager|"
    r"fighter agent|boxing management|fight team director|cutman)\b", re.I)
PRIORITY = re.compile("|".join([*PARTNER_ROLES.values(), COUNT.pattern,
                                *(SIGNALS[k] for k in ("limited", "software", "pdf", "remote", "growth", "paid", "tracking"))]), re.I)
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


def read_only(path):
    """Open a live SQLite file another service writes, without ever writing or locking it ourselves."""
    for mode in ("mode=ro", "mode=ro&immutable=1"):
        try:
            db = sqlite3.connect(f"file:{path}?{mode}", uri=True)
            db.execute("SELECT 1 FROM sqlite_master").fetchall()
            db.row_factory = sqlite3.Row
            return db
        except sqlite3.OperationalError:
            continue
    raise RuntimeError(f"cannot open {path} read-only")


def candidates(path, keywords, coach_words=(), prefer_under=None, fight_words=()):
    """Public profiles from discovery whose bio mentions a combat-sport keyword. Bios that read like a coach,
    gym or club come first; within that, commercial and partner clues first, then accounts under `prefer_under` followers, then unknown counts, then
    bigger accounts (a ranking only, never a rejection); then UNLXCK's own connections. Blacklisted are skipped.
    With coach_words, coach-like and other bios alternate so coaches and athletes are both supplied; other bios
    that mention an upcoming fight or camp (fight_words) come first in their group."""
    db = read_only(path)
    rows = db.execute("""
        SELECT a.user_id, a.username, a.bio, a.status, a.is_private, a.follower_count, a.following_count,
               a.follows_me, a.i_follow, a.source,
               (SELECT group_concat(t.username, ', ') FROM athlete_sources s JOIN scan_targets t
                  ON t.target_id = s.target_id WHERE s.user_id = a.user_id) AS seeds
        FROM athletes a
        WHERE a.status != 'blacklisted' AND COALESCE(a.is_private, 0) = 0 AND COALESCE(a.bio, '') != ''
        ORDER BY COALESCE(a.follows_me, 0) DESC, (a.status = 'qualified') DESC, a.checked_at DESC""").fetchall()
    db.close()
    pattern = re.compile("|".join(re.escape(k) for k in keywords), re.I)
    coachy = re.compile("|".join(re.escape(k) for k in coach_words), re.I) if coach_words else None
    rows = [r for r in rows if r["username"] and (pattern.search(r["bio"]) or SPECIALIST.search(r["bio"])) and not outside_focus(r["bio"])]
    def size(r):  # 0 preferred, 1 unknown (never guessed), 2 larger accounts
        n = r["follower_count"]
        return 1 if n is None or not prefer_under else 0 if n < prefer_under else 2
    fighty = re.compile("|".join(re.escape(k) for k in fight_words), re.I) if fight_words else None
    rows.sort(key=size)  # stable: keeps the SQL order within each size group
    if coachy:
        coachy = re.compile(f"{coachy.pattern}|{SPECIALIST.pattern}", re.I)
        coaches = [r for r in rows if coachy.search(r["bio"])]
        coaches.sort(key=lambda r: not (PROGRAMME.search(r["bio"]) or PRIORITY.search(r["bio"]) or SPECIALIST.search(r["bio"])))
        others = [r for r in rows if not coachy.search(r["bio"])]
        if fighty:
            others.sort(key=lambda r: not fighty.search(r["bio"]))
        rows = [r for pair in zip_longest(coaches, others) for r in pair if r is not None]
    for r in rows:
        connected = bool(r["follows_me"])
        yield {"user_id": str(r["user_id"]), "handle": r["username"].lower(), "bio": r["bio"], "followers": r["follower_count"],
               "following": r["following_count"] or 0, "private": bool(r["is_private"]), "connected": connected,
               "coach_like": bool(coachy and coachy.search(r["bio"])),
               "seed_detail": "follows UNLXCK" if connected else
               f"follower of @{r['seeds'] or r['source'] or 'unknown'}"}


class Graph:
    """Business Discovery: public profile and recent posts of professional accounts, by username."""

    FIELDS = ("business_discovery.username({u}){{username,name,biography,followers_count,"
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
        """{name, followers, posts: [{date, caption, url}]} or None (personal account, missing, rate limited)."""
        if not self.enabled:
            return None
        url = (f"https://graph.facebook.com/{self.version}/{self.user_id}?fields="
               f"{quote(self.FIELDS.format(u=handle), safe='{}(),.')}&access_token={self.token}")
        self.calls += 1
        try:
            data = self.get(url).get("business_discovery")
        except (HTTPError, URLError, OSError, ValueError):
            return None
        if not data:
            return None
        posts = [{"date": (p.get("timestamp") or "")[:10], "caption": (p.get("caption") or "")[:400],
                  "url": p.get("permalink")} for p in (data.get("media") or {}).get("data") or []]
        return {"name": data.get("name"), "followers": data.get("followers_count"), "posts": posts}
