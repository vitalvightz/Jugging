"""Account-level safety shared with the VPS follow/unfollow worker and discovery.

`account.halt` in the shared folder stops every Instagram job (this sender, worker.py,
discovery.py) until a person checks the account and runs `resume`. `account.lock`
makes DMs and follow/unfollow actions take turns: they never run at the same moment.
Both files use the same format and flock semantics as the patched worker.py/discovery.py.
"""
import fcntl
import json
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

# The account itself is restricted or unauthenticated: stop everything.
HALT_ERRORS = {
    "LoginRequired", "ClientLoginRequired", "ReloginAttemptExceeded", "TwoFactorRequired",
    "BadPassword", "BadCredentials", "ChallengeError", "ChallengeRequired", "ChallengeRedirection",
    "ChallengeSelfieCaptcha", "ChallengeUnknownStep", "SelectContactPointRecoveryForm",
    "RecaptchaChallengeForm", "SubmitPhoneNumberForm", "LegacyForceSetNewPasswordForm",
    "CaptchaChallengeRequired", "FeedbackRequired", "SignupSpamError", "PleaseWaitFewMinutes",
    "RateLimitError", "ClientThrottledError", "ClientForbiddenError", "ClientUnauthorizedError",
    "AccountSuspended", "SentryBlock", "ProxyAddressIsBlocked",
}
# One prospect is unavailable (deleted, renamed, not found, private, DMs closed):
# log it, skip that prospect and continue. Never a shared halt.
TARGET_ERRORS = {
    "UserNotFound", "ClientNotFoundError", "PrivateAccount", "InvalidTargetUser",
    "DirectMessageRequestsDisabled", "MediaNotFound", "MediaUnavailable",
}


# The request never got a clear answer (connection dropped, timeout). Not an account
# signal: stop this tick and try again later. Repeated transient failures escalate to a halt.
TRANSIENT_ERRORS = {
    "ClientConnectionError", "ClientRequestTimeout", "ClientIncompleteReadError",
    "ConnectionError", "Timeout", "ConnectTimeout", "ReadTimeout", "ChunkedEncodingError",
    "TimeoutError", "ConnectionResetError", "ConnectionRefusedError", "ConnectionAbortedError",
    "SessionUnreadable",
}


def classify(error):
    """'halt' (account), 'target' (one prospect), 'transient' (network); unknown errors -> 'halt'."""
    names = {cls.__name__ for cls in type(error).__mro__}
    if names & HALT_ERRORS:
        return "halt"
    if names & TARGET_ERRORS:
        return "target"
    if names & TRANSIENT_ERRORS:
        return "transient"
    return "halt"


class Halted(BaseException):
    """Not an Exception, so prospect-level `except Exception` handlers never swallow it."""


def read_halt(shared):
    path = Path(shared) / "account.halt"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8") or "{}")
    except ValueError:
        return {"reason": "unreadable halt file"}


def write_halt(shared, reason, source):
    """Idempotent: the first halt reason is kept until a person resumes."""
    path = Path(shared) / "account.halt"
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"reason": reason, "source": source,
                               "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}),
                   encoding="utf-8")
    os.replace(tmp, path)


def clear_halt(shared):
    path = Path(shared) / "account.halt"
    if path.exists():
        path.unlink()
        return True
    return False


def check_halt(shared):
    halt = read_halt(shared)
    if halt:
        raise Halted(f"account halted: {halt.get('reason')} ({halt.get('source')}, {halt.get('at')})")


@contextmanager
def account_lock(shared, timeout=0):
    """Same flock as filelock.FileLock, so worker.py/discovery.py and this sender exclude each other."""
    path = Path(shared) / "account.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o666)
    except PermissionError:  # created by the root-run worker; flock works on a read-only fd too
        fd = os.open(path, os.O_RDONLY)
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("another Instagram job holds the account lock")
                time.sleep(1)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
