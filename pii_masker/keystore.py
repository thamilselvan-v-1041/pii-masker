"""Per-project encryption keys.

Default: OS keychain (macOS Keychain / Windows Credential Manager) via `keyring`.
Fallback, or when PII_MASKER_KEYSTORE=file: a key file readable only by the user.
"""

from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet

SERVICE = "pii-masker"


def _use_file() -> bool:
    return os.environ.get("PII_MASKER_KEYSTORE", "keychain").lower() == "file"


def _key_file(data_dir: Path, project_id: str) -> Path:
    d = data_dir / ".keys"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d / f"{project_id}.key"


def get_or_create_key(data_dir: Path, project_id: str) -> bytes:
    if not _use_file():
        try:
            import keyring

            k = keyring.get_password(SERVICE, project_id)
            if k:
                return k.encode()
            k = Fernet.generate_key().decode()
            keyring.set_password(SERVICE, project_id, k)
            return k.encode()
        except Exception:
            pass  # fall back to key file
    f = _key_file(data_dir, project_id)
    if f.exists():
        return f.read_bytes().strip()
    k = Fernet.generate_key()
    f.write_bytes(k)
    os.chmod(f, 0o600)
    return k


def delete_key(data_dir: Path, project_id: str) -> None:
    f = _key_file(data_dir, project_id)
    if f.exists():
        f.write_bytes(os.urandom(64))
        f.unlink()
    if not _use_file():
        try:
            import keyring

            keyring.delete_password(SERVICE, project_id)
        except Exception:
            pass
