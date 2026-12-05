"""Encrypted, per-user, short-lived storage for uploaded statements and screenshots.

- Files are encrypted at rest with Fernet (AES-128-CBC + HMAC-SHA256).
- The key comes from PIA_SECRET_KEY, or a key file created with 0600 permissions.
- Each user only sees their own directory; ids are random and checked.
- Raw uploads expire after PIA_UPLOAD_TTL_HOURS (default 24) and can be deleted any time.
- File names are stored hashed: a broker statement's name often contains a client id.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from ..research.data import DATA_DIR

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".webp", ".pdf", ".csv", ".tsv", ".txt", ".xlsx", ".xlsm"}
_MAGIC = {
    ".png": [b"\x89PNG"], ".jpg": [b"\xff\xd8"], ".jpeg": [b"\xff\xd8"], ".webp": [b"RIFF"],
    ".pdf": [b"%PDF"], ".xlsx": [b"PK"], ".xlsm": [b"PK"],
}


class UploadRejected(ValueError):
    pass


def _key(base: Path) -> bytes:
    env = os.getenv("PIA_SECRET_KEY")
    if env:
        return env.encode()
    kf = base / ".key"
    if not kf.exists():
        base.mkdir(parents=True, exist_ok=True)
        kf.write_bytes(Fernet.generate_key())
        os.chmod(kf, 0o600)
    return kf.read_bytes()


def _safe_user(user: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", user or ""):
        raise PermissionError("invalid user id")
    return user


def validate_upload(filename: str, data: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise UploadRejected(f"file type {ext or '(none)'} not supported")
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadRejected("file larger than 25 MB")
    if not data:
        raise UploadRejected("empty file")
    magic = _MAGIC.get(ext)
    if magic and not any(data.startswith(m) for m in magic):
        raise UploadRejected("file content does not match its extension")
    return ext


class SecureFileStore:
    def __init__(self, base: Optional[Path] = None, ttl_hours: Optional[float] = None):
        self.base = Path(base or DATA_DIR / "uploads_secure")
        self.ttl = 3600 * (ttl_hours if ttl_hours is not None else float(os.getenv("PIA_UPLOAD_TTL_HOURS", "24")))
        self.fernet = Fernet(_key(self.base))

    def _dir(self, user: str) -> Path:
        d = self.base / _safe_user(user)
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        return d

    def put(self, user: str, filename: str, data: bytes) -> dict:
        ext = validate_upload(filename, data)
        fid = secrets.token_hex(16)
        d = self._dir(user)
        (d / f"{fid}.bin").write_bytes(self.fernet.encrypt(data))
        meta = {"id": fid, "ext": ext, "name_hash": hashlib.sha256(filename.encode()).hexdigest()[:12],
                "display_name": f"upload{ext}", "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data), "created": time.time()}
        (d / f"{fid}.json").write_text(json.dumps(meta))
        return meta

    def get(self, user: str, fid: str) -> bytes:
        if not re.fullmatch(r"[0-9a-f]{32}", fid):
            raise PermissionError("invalid file id")
        p = self._dir(user) / f"{fid}.bin"
        if not p.exists():
            raise FileNotFoundError(fid)
        try:
            return self.fernet.decrypt(p.read_bytes())
        except InvalidToken as exc:
            raise PermissionError("file cannot be decrypted with this key") from exc

    def list(self, user: str) -> list[dict]:
        self.purge_expired()
        return [json.loads(p.read_text()) for p in sorted(self._dir(user).glob("*.json"))]

    def delete(self, user: str, fid: str) -> bool:
        if not re.fullmatch(r"[0-9a-f]{32}", fid):
            raise PermissionError("invalid file id")
        d = self._dir(user)
        found = False
        for suffix in (".bin", ".json"):
            p = d / f"{fid}{suffix}"
            if p.exists():
                p.unlink()
                found = True
        return found

    def delete_all(self, user: str) -> int:
        return sum(self.delete(user, m["id"]) for m in self.list(user))

    def purge_expired(self) -> int:
        n, now = 0, time.time()
        if not self.base.exists():
            return 0
        for meta in self.base.glob("*/*.json"):
            try:
                created = json.loads(meta.read_text())["created"]
            except (ValueError, KeyError):
                continue
            if now - created > self.ttl:
                meta.with_suffix(".bin").unlink(missing_ok=True)
                meta.unlink(missing_ok=True)
                n += 1
        return n
