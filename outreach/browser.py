"""Instagram through a real Chromium browser with its own persistent, manually logged-in profile.

It offers the same small client interface outreach.instagram.Instagram used from instagrapi,
so the campaign engine, journal, verification and recovery code are unchanged.

- Reads (profile lookup, threads, message requests) call Instagram's own web JSON endpoints
  from inside the logged-in page, so verification still works on exact message IDs.
- Sends and likes use the page itself, the same route the laptop flows used:
  Direct -> New message -> pick the exact username -> Chat -> type -> Enter.
- Any login page, challenge/checkpoint, or "try again later" response raises an error the
  account module classifies as a shared halt. Playwright is imported lazily.
"""
import json
import signal
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

WEB = "https://www.instagram.com"
APP_ID = "936619743392459"  # Instagram web app ID, sent by instagram.com itself
# Playwright's defaults mark the browser as automated (navigator.webdriver = true), which makes
# Instagram's CAPTCHA fail however it is answered. Drop that flag.
# handle_sig*=False: on `docker compose stop` only Python gets SIGTERM and finishes the step;
# Playwright must not close the browser underneath it.
LAUNCH = {"ignore_default_args": ["--enable-automation"],
          "handle_sigterm": False, "handle_sigint": False, "handle_sighup": False,
          "args": ["--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled",
                   "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]}  # no WebRTC leak around the proxy


def proxy_options():
    from .netcheck import proxy
    return {"proxy": {"server": proxy()}} if proxy() else {}


# Names match account.HALT_ERRORS / TARGET_ERRORS / TRANSIENT_ERRORS.
class LoginRequired(Exception):
    pass

class ChallengeRequired(Exception):
    pass

class FeedbackRequired(Exception):
    pass

class PleaseWaitFewMinutes(Exception):
    pass

class ClientForbiddenError(Exception):
    pass

class UserNotFound(Exception):
    pass

class DirectMessageRequestsDisabled(Exception):
    pass

class ClientConnectionError(Exception):
    pass

class SendNotConfirmed(Exception):  # unknown -> halt (fail closed)
    pass



def api_error(status, body):
    """Map an Instagram web API failure to an error class, or None when the response is fine."""
    data = body if isinstance(body, dict) else {}
    message = str(data.get("message") or "").lower()
    if "checkpoint" in message or "challenge" in message or data.get("checkpoint_url") or data.get("challenge"):
        return ChallengeRequired(message or "challenge")
    if "login_required" in message or status == 401 or data.get("require_login"):
        return LoginRequired(message or str(status))
    if "feedback_required" in message or data.get("spam"):
        return FeedbackRequired(data.get("feedback_message") or message)
    if status == 429 or "wait a few minutes" in message:
        return PleaseWaitFewMinutes(message or "429")
    if status == 404:
        return UserNotFound(message or "404")
    if status == 403:
        return ClientForbiddenError(message or "403")
    if status >= 500:
        return ClientConnectionError(f"HTTP {status}")
    if status >= 400 or data.get("status") == "fail":
        return ClientForbiddenError(message or f"HTTP {status}")
    return None


def message_of(item, thread_id=None):
    """A v1 Direct item as the attributes outreach.instagram reads."""
    link = item.get("link") or {}
    return SimpleNamespace(
        id=str(item.get("item_id")), user_id=str(item.get("user_id")),
        timestamp=datetime.fromtimestamp(int(item.get("timestamp", 0)) / 1_000_000, tz=timezone.utc),
        text=item.get("text") if item.get("item_type") == "text" else None,
        link=SimpleNamespace(text=link.get("text")) if link else None,
        is_sent_by_viewer=bool(item.get("is_sent_by_viewer")), thread_id=thread_id)


def thread_of(data):
    thread_id = str(data.get("thread_id"))
    return SimpleNamespace(id=thread_id, users=[SimpleNamespace(pk=str(u.get("pk") or u.get("pk_id")))
                                                for u in data.get("users") or []],
                           messages=[message_of(i, thread_id) for i in data.get("items") or []])


class BrowserClient:
    def __init__(self, profile_dir, username, headless=False, timeout_ms=30_000):
        self.profile_dir, self.username = Path(profile_dir), username.lower()
        self.headless, self.timeout_ms = headless, timeout_ms
        self._pw = self._context = self._page = None
        self._handles = {}  # user_id -> username, filled by user_id_from_username

    # --- browser lifecycle: opened on first use, closed after each tick to free RAM ---
    @property
    def page(self):
        if self._page is None:
            self._open()
            self._check_page()
        return self._page

    def _open(self):
        if self._page is None:
            from playwright.sync_api import sync_playwright
            self.profile_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._pw = sync_playwright().start()
            self._context = self._pw.chromium.launch_persistent_context(
                str(self.profile_dir), headless=self.headless, locale="en-GB",
                timezone_id="Europe/London", viewport={"width": 1280, "height": 860}, **LAUNCH, **proxy_options())
            self._context.set_default_timeout(self.timeout_ms)
            self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
            self._page.goto(WEB + "/", wait_until="domcontentloaded")

    def close(self):
        if self._context is not None:
            self._context.close()
            self._pw.stop()
        self._pw = self._context = self._page = None

    def _goto(self, url):
        self._page.goto(url, wait_until="domcontentloaded")
        self._check_page()

    def _check_page(self):
        url = self._page.url
        if "/challenge" in url or "/checkpoint" in url or "/suspended" in url:
            raise ChallengeRequired(url)
        if "/accounts/login" in url:
            raise LoginRequired(url)
        if self._page.get_by_text("Try again later", exact=False).count():
            raise FeedbackRequired("Instagram showed 'Try again later'")

    @property
    def user_id(self):
        for cookie in self.page.context.cookies(WEB):
            if cookie["name"] == "ds_user_id":
                return cookie["value"]
        raise LoginRequired("no Instagram session in the browser profile")

    def _api(self, path, method="GET", form=None):
        result = self.page.evaluate(
            """async ([path, method, form, appId]) => {
                const csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || "";
                try {
                  const r = await fetch(path, {method, credentials: "include",
                    headers: {"X-IG-App-ID": appId, "X-CSRFToken": csrf, "X-Requested-With": "XMLHttpRequest",
                              ...(form ? {"Content-Type": "application/x-www-form-urlencoded"} : {})},
                    body: form ? new URLSearchParams(form).toString() : undefined});
                  return {status: r.status, url: r.url, text: await r.text()};
                } catch (e) { return {status: 0, text: String(e)}; }
            }""", [path, method, form, APP_ID])
        if result["status"] == 0:
            raise ClientConnectionError(result["text"])
        if "/accounts/login" in result.get("url", ""):
            raise LoginRequired(result["url"])
        try:
            body = json.loads(result["text"])
        except ValueError:
            body = None
        error = api_error(result["status"], body)
        if error:
            raise error
        if body is None:
            raise ClientForbiddenError(f"non-JSON response from {path}")
        return body

    # --- the interface outreach.instagram.Instagram uses ---------------------------
    def user_id_from_username(self, handle):
        body = self._api(f"/api/v1/users/web_profile_info/?username={handle}")
        user = (body.get("data") or {}).get("user")
        if not user:
            raise UserNotFound(handle)
        self._handles[str(user["id"])] = user["username"]
        return str(user["id"])

    def direct_thread_by_participants(self, user_ids):
        body = self._api(f"/api/v1/direct_v2/threads/get_by_participants/?recipient_users=[{int(user_ids[0])}]")
        return {"thread": body.get("thread") or {}}

    def direct_thread(self, thread_id, amount=20):
        return thread_of(self._api(f"/api/v1/direct_v2/threads/{int(thread_id)}/?limit={amount}")["thread"])

    def direct_pending_inbox(self, amount=20):
        body = self._api(f"/api/v1/direct_v2/pending_inbox/?limit={amount}")
        return [thread_of(t) for t in (body.get("inbox") or {}).get("threads") or []]

    def user_medias(self, user_id, amount):
        """The first posts/reels on the profile grid, newest first (the laptop flow liked posts[3])."""
        self._goto(f"{WEB}/{self._handles[str(user_id)]}/")
        self.page.wait_for_timeout(2500)
        links = self.page.locator("main a[href*='/p/'], main a[href*='/reel/']")
        hrefs = [links.nth(i).get_attribute("href") for i in range(min(links.count(), amount))]
        return [SimpleNamespace(id=h.strip("/").split("/")[-1]) for h in hrefs if h]

    def media_like(self, shortcode):
        self._goto(f"{WEB}/p/{shortcode}/")
        like = self.page.locator("svg[aria-label='Like']").first
        if like.count():  # already liked shows "Unlike": leave it
            like.click()
            self.page.wait_for_timeout(1500)
        self._check_page()
        return True

    def direct_send(self, text, user_ids=()):
        """Type and send in the browser, then return the message as Instagram recorded it."""
        user_id = str(user_ids[0])
        username = self._handles[user_id]
        started = time.time()
        page = self.page
        self._goto(f"{WEB}/direct/inbox/")
        page.get_by_role("button", name="New message").or_(page.get_by_label("New message")).first.click()
        page.get_by_placeholder("Search...").or_(page.locator("input[name='queryBox']")).first.fill(username)
        page.wait_for_timeout(2500)
        match = page.get_by_role("dialog").get_by_text(username, exact=True)
        if not match.count():
            raise DirectMessageRequestsDisabled(f"@{username} not offered as a recipient")
        match.first.click()
        page.get_by_role("button", name="Chat").or_(page.get_by_role("button", name="Next")).first.click()
        box = page.get_by_role("textbox", name="Message").or_(page.locator("div[contenteditable='true']")).first
        box.click()
        box.type(text, delay=25)
        page.keyboard.press("Enter")
        self._check_page()
        # Return the message exactly as Instagram stored it; the caller verifies it again.
        for _ in range(10):
            page.wait_for_timeout(2000)
            found = self.direct_thread_by_participants([user_id]).get("thread")
            if found.get("thread_id"):
                thread = self.direct_thread(found["thread_id"])
                ours = [m for m in thread.messages if m.is_sent_by_viewer
                        and ((m.text or (m.link.text if m.link else "")) or "").strip() == text.strip()
                        and m.timestamp.timestamp() >= started - 60]
                if ours:
                    return max(ours, key=lambda m: m.timestamp)
        raise SendNotConfirmed(f"message to @{username} not visible in the thread after sending")

    def login(self, wait_minutes=15):
        """A person logs in (password, 2FA, any CAPTCHA) on the shared screen.

        The login browser is plain Chromium on the same profile, with no automation driver
        attached at all, so Instagram sees an ordinary browser. Playwright only opens the
        profile afterwards, to confirm the session.
        """
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            executable = pw.chromium.executable_path
        self.profile_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        log = Path("/tmp/login-chromium.log")
        # --no-sandbox: Chromium's own sandbox cannot start inside Docker as a non-root user and
        # exits at once (Playwright passes the same flag); the container is the isolation here.
        with log.open("wb") as out:
            browser = subprocess.Popen([
                executable, f"--user-data-dir={self.profile_dir}", "--no-sandbox", "--no-first-run",
                "--no-default-browser-check", "--lang=en-GB", "--window-position=0,0", "--window-size=1280,900",
                "--disable-dev-shm-usage", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                *([f"--proxy-server={p}"] if (p := proxy_options().get("proxy", {}).get("server")) else []),
                f"{WEB}/accounts/login/"], stdout=out, stderr=subprocess.STDOUT)
        deadline = time.time() + wait_minutes * 60
        try:
            while time.time() < deadline and browser.poll() is None and not self._has_session_cookie():
                time.sleep(5)
            if browser.poll() is not None and not self._has_session_cookie():
                tail = log.read_text(errors="replace").strip().splitlines()[-5:]
                raise RuntimeError(f"login browser exited early (code {browser.returncode}): " + " | ".join(tail))
            time.sleep(5)  # let the browser finish the post-login redirects
        finally:
            if browser.poll() is None:
                browser.send_signal(signal.SIGTERM)  # a clean exit writes the cookies to disk
                browser.wait(timeout=30)
        for cookie in self.page.context.cookies(WEB):
            if cookie["name"] == "ds_user_id":
                return cookie["value"]
        raise LoginRequired("no login within the time allowed")

    def _has_session_cookie(self):
        for path in (self.profile_dir / "Default" / "Network" / "Cookies", self.profile_dir / "Default" / "Cookies"):
            if path.exists():
                try:
                    with sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True) as db:
                        if db.execute("SELECT 1 FROM cookies WHERE host_key LIKE '%instagram.com' "
                                      "AND name = 'sessionid'").fetchone():
                            return True
                except sqlite3.Error:
                    pass
        return False
