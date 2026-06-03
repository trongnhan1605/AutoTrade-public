"""Helpers for encrypting managed exchange credentials before persisting them."""
from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken


_PREFIX = 'enc:'


def _get_cipher() -> Fernet:
    secret = os.getenv('CREDENTIAL_ENCRYPTION_KEY', '').strip()
    if not secret:
        raise RuntimeError('Missing CREDENTIAL_ENCRYPTION_KEY for managed account credential encryption')

    digest = hashlib.sha256(secret.encode('utf-8')).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def is_encrypted_value(value: str | None) -> bool:
    return isinstance(value, str) and value.startswith(_PREFIX)


def encrypt_credential(value: str | None) -> str:
    if not value:
        return ''
    if is_encrypted_value(value):
        return value
    token = _get_cipher().encrypt(value.encode('utf-8')).decode('utf-8')
    return f'{_PREFIX}{token}'


def decrypt_credential(value: str | None) -> str:
    if not value:
        return ''
    if not is_encrypted_value(value):
        return value

    token = value[len(_PREFIX):]
    try:
        return _get_cipher().decrypt(token.encode('utf-8')).decode('utf-8')
    except InvalidToken as exc:
        raise RuntimeError('Unable to decrypt managed account credential. Check CREDENTIAL_ENCRYPTION_KEY.') from exc