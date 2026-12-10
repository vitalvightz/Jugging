"""Instagram access: resolve, read the thread, detect replies, like, send and verify.

The client is instagrapi on the follow worker's session (config `instagram_session`, read-only)
or, without it, outreach.browser.BrowserClient (a logged-in Chromium profile); tests pass a fake.
Every call checks the shared halt file first.
"""
import json
from datetime import timedelta, timezone
from pathlib import Path

from .account import HALT_ERRORS, check_halt


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


TIMEOUT = (10, 45)  # connect, read: a hung request fails instead of holding the shared account lock


class SessionUnreadable(Exception):
    """session.json is not valid JSON right now (e.g. caught mid-rewrite): skip this tick, no halt."""


def instagrapi_client(session_path, proxy=""):
    """instagrapi on the follow worker's session.json, mounted read-only.

    Never logs in and never saves: load_settings only reads the file, no password is held (so
    instagrapi cannot relogin), and dump_settings is never called.
    """
    from instagrapi import Client
    client = Client()
    client.delay_range = [1, 3]
    try:
        client.load_settings(Path(session_path))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise SessionUnreadable(f"{session_path}: {type(error).__name__}") from None
    if proxy:
        client.set_proxy(proxy)
    for session in (client.private, client.public):
        def request(method, url, _send=session.request, **kwargs):
            kwargs.setdefault("timeout", TIMEOUT)  # instagrapi passes none: curl would wait forever
            return _send(method, url, **kwargs)
        session.request = request
    return client


class Instagram:
    def __init__(self, profile_dir, shared, client=None, username="", session_path=""):
        self.shared, self.session_path = shared, session_path
        if client is None and not session_path:
            from .browser import BrowserClient
            client = BrowserClient(Path(profile_dir), username)
        self._client = client

    @property
    def client(self):
        """instagrapi: loaded from session.json on first use in each tick (see close)."""
        if self._client is None:
            from .netcheck import proxy
            self._client = instagrapi_client(self.session_path, proxy())
        return self._client

    def close(self):
        """End of a tick: free the browser, or drop instagrapi so the next tick re-reads session.json."""
        if self.session_path:
            self._client = None
        elif hasattr(self._client, "close"):
            self._client.close()

    def _call(self, name, *args, **kwargs):
        check_halt(self.shared)
        return getattr(self.client, name)(*args, **kwargs)

    @property
    def me(self):
        return str(self.client.user_id)

    def resolve(self, handle):
        try:
            return str(self._call("user_id_from_username", handle))
        except Exception as error:
            # instagrapi answers "not found" from the private API, then retries on the public web
            # API, which fails with ClientBadRequestError and hides the real answer. Surface the
            # "not found" so the prospect is skipped instead of halting every Instagram job.
            # Never downgrade an account signal: if the error or anything chained before the
            # "not found" is a halt error (e.g. ChallengeRequired), it propagates unchanged.
            link = error
            for _ in range(6):
                if link is None:
                    break
                names = {c.__name__ for c in type(link).__mro__}
                if names & HALT_ERRORS:
                    raise
                if link is not error and "ClientNotFoundError" in names:
                    raise link from None
                link = link.__context__
            raise

    def thread(self, user_id):
        """The one-to-one thread with this user, or None when none exists."""
        found = self._call("direct_thread_by_participants", [int(user_id)])
        thread_id = ((found or {}).get("thread") or {}).get("thread_id")
        if not thread_id:
            return None
        return self._call("direct_thread", int(thread_id), amount=20)

    def pending_from(self, user_id):
        """Any message request from this user waiting in the requests folder."""
        for thread in self._call("direct_pending_inbox", 20):
            if [str(u.pk) for u in thread.users] == [str(user_id)] and thread.messages:
                return thread
        return None

    def reply_after_last_outbound(self, thread, user_id):
        """Newest message from the recipient sent after our newest message, if any."""
        ours = [utc(m.timestamp) for m in thread.messages if self._ours(m)]
        last_ours = max(ours) if ours else None
        theirs = [m for m in thread.messages if str(m.user_id) == str(user_id)
                  and (last_ours is None or utc(m.timestamp) > last_ours)]
        return max(theirs, key=lambda m: m.timestamp) if theirs else None

    @staticmethod
    def body(message):
        """Text of a plain message, or of a link message (copy containing a URL is sent as a link)."""
        return (message.text or (message.link.text if getattr(message, "link", None) else "") or "").strip()

    def _ours(self, message):
        return bool(message.is_sent_by_viewer) or str(message.user_id) == self.me

    def like_fourth_post(self, user_id):
        medias = self._call("user_medias", user_id, 4)
        if len(medias) < 4:
            return None
        self._call("media_like", medias[3].id)
        return medias[3].id

    def send(self, user_id, text):
        return self._call("direct_send", text, user_ids=[int(user_id)])

    def find_sent(self, user_id, text, after, exclude_ids=(), message_id=None, thread_id=None):
        """Return our message in this user's one-to-one thread, or None.

        With message_id: that exact ID must be in the thread, from us, with our text.
        Without it (crash recovery): one message from us with exactly this text, sent
        after the reservation, whose ID is not already claimed by another journal row.
        """
        thread = self.thread(user_id)
        if thread is None or [str(u.pk) for u in thread.users] != [str(user_id)]:
            return None
        if thread_id and str(thread.id) != str(thread_id):
            return None
        floor = utc(after) - timedelta(seconds=60)  # allow small clock skew
        matches = [m for m in thread.messages if self._ours(m) and self.body(m) == text.strip()
                   and utc(m.timestamp) >= floor and str(m.id) not in exclude_ids
                   and (message_id is None or str(m.id) == str(message_id))]
        if len(matches) != 1:
            return None
        return thread, matches[0]
