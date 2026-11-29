"""Connector secret storage.

Webhook secrets must be usable by the server (to verify HMAC signatures)
but must never appear in plain text in the UI, API responses or logs.
We encrypt them at rest with Fernet, keyed from the app SECRET_KEY, and
only ever expose a masked form (last 4 characters) outside this module.
"""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from .config import SECRET_KEY


def _fernet() -> Fernet:
    # Derive a stable 32-byte key from the app secret.
    digest = hashlib.sha256(SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plain: str) -> str:
    """Encrypt a connector secret for storage. Returns an opaque token."""
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str:
    """Decrypt a stored secret. Raises ValueError on a bad token."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise ValueError("Stored secret could not be decrypted")


def mask_secret(plain: str) -> str:
    """Masked form for display: '••••••••ab12' (last 4 chars only)."""
    if not plain:
        return "—"
    return "•" * max(4, len(plain) - 4) + plain[-4:]
