"""Encrypting secrets stored in the database (e.g. Immich API keys).

The key comes from BOARD_SECRET_KEY (a Fernet key) or, if that isn't
set, from a key file next to the database that's created on first use.
"""

import os

from cryptography.fernet import Fernet, InvalidToken

from . import db

_fernet = {}  # key file / env -> Fernet


def _box():
    env = os.getenv("BOARD_SECRET_KEY", "")
    if env:
        cache_key = "env"
        key = env.encode()
    else:
        path = os.path.join(os.path.dirname(db.DB_FILE) or ".", "secret.key")
        cache_key = path
        if path not in _fernet:
            if not os.path.exists(path):
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(Fernet.generate_key())
            with open(path, "rb") as f:
                key = f.read().strip()
    if cache_key not in _fernet:
        _fernet[cache_key] = Fernet(key)
    return _fernet[cache_key]


def encrypt(text):
    return _box().encrypt(text.encode()).decode() if text else ""


def decrypt(token):
    if not token:
        return ""
    try:
        return _box().decrypt(token.encode()).decode()
    except InvalidToken:
        return ""


def hint(token):
    """The last 4 characters of a stored secret, for "••••3f9a"."""
    value = decrypt(token)
    return value[-4:] if len(value) >= 4 else ""
