"""Token-based auth for this internal hospital tool.

No public self-serve signup: tokens are issued out-of-band by an admin via
scripts/issue_token.py (or by an existing admin through POST /auth/tokens).
Tokens are stored only as a salted HMAC hash — the plaintext is shown to the
issuer exactly once and never persisted.
"""
import hashlib
import hmac
import secrets

from app.config import get_settings


def generate_plaintext_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(plaintext_token: str) -> str:
    secret = get_settings().token_hash_secret.encode()
    return hmac.new(secret, plaintext_token.encode(), hashlib.sha256).hexdigest()
