"""Shared Instagram account halt and lock for worker.py and discovery.py (copy next to them).

Same files and format as outreach/account.py. While `shared/account.halt` exists, no job
touches Instagram. A person removes it (outreach `resume`) after checking the account.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from filelock import FileLock

SHARED = Path(__file__).resolve().parent / 'shared'
HALT = SHARED / 'account.halt'
# Keep in step with outreach/account.py HALT_ERRORS.
HALT_ERRORS = {
    'LoginRequired', 'ClientLoginRequired', 'ReloginAttemptExceeded', 'TwoFactorRequired',
    'BadPassword', 'BadCredentials', 'ChallengeError', 'ChallengeRequired', 'ChallengeRedirection',
    'ChallengeSelfieCaptcha', 'ChallengeUnknownStep', 'SelectContactPointRecoveryForm',
    'RecaptchaChallengeForm', 'SubmitPhoneNumberForm', 'LegacyForceSetNewPasswordForm',
    'CaptchaChallengeRequired', 'FeedbackRequired', 'SignupSpamError', 'PleaseWaitFewMinutes',
    'RateLimitError', 'ClientThrottledError', 'ClientForbiddenError', 'ClientUnauthorizedError',
    'AccountSuspended', 'SentryBlock', 'ProxyAddressIsBlocked',
}


def account_halted():
    if HALT.exists():
        print(f'Account halted: {HALT.read_text(encoding="utf-8", errors="replace").strip()}. Skipping.')
        return True
    return False


def halt_on_account_error(error, source):
    """Write the shared halt for account-level errors only; prospect errors are ignored here."""
    if not HALT_ERRORS & {cls.__name__ for cls in type(error).__mro__}:
        return False
    SHARED.mkdir(exist_ok=True)
    if not HALT.exists():
        HALT.write_text(json.dumps({
            'reason': f'{type(error).__name__} during {source}', 'source': source,
            'at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        }), encoding='utf-8')
    print(f'Account halted after {type(error).__name__}; all Instagram jobs stop until it is cleared.')
    return True


def account_lock(timeout=0):
    """DMs and follow/unfollow actions take turns on the account (same lock as the sender)."""
    SHARED.mkdir(exist_ok=True)
    return FileLock(str(SHARED / 'account.lock'), timeout=timeout)
