"""One-click access link: /?code=... is remembered in a cookie, then removed from the address bar.

This keeps casual visitors out. It is not a login.
"""
import hashlib
import hmac
import os
import re

COOKIE = "access"


def access_code():
    """The configured code, or None if it is missing or unsuitable (in which case nobody gets in)."""
    code = os.environ.get("ACCESS_CODE", "").strip()
    return code if re.fullmatch(r"[A-Za-z0-9_-]{12,}", code) else None


def pass_for(code):
    """What the cookie holds. Changing the code makes every earlier cookie invalid."""
    return hmac.new(code.encode(), b"invoice-app-access", hashlib.sha256).hexdigest()


def same(a, b):
    return hmac.compare_digest((a or "").encode(), b.encode())
