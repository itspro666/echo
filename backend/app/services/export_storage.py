"""Private storage for user export archives.

Archives live in one directory on the API host, outside any static or public
path, under a key that is the export request's UUID and nothing else. The key is
validated before it becomes a path, so a crafted value cannot escape the
directory, and the file is written to a temporary name and renamed, so a partial
archive is never visible under its final name.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

from app.core.config import settings


class ExportStorageError(Exception):
    """Raised when an archive cannot be written, found or removed."""


def storage_key_for(request_id: uuid.UUID) -> str:
    return f"{request_id}.zip"


def storage_root() -> Path:
    return Path(settings.export_storage_dir)


def path_for(storage_key: str) -> Path:
    """Resolve a key to a path inside the export directory, or refuse it."""
    name = Path(storage_key).name
    if name != storage_key or name in ("", ".", "..") or not name.endswith(".zip"):
        raise ExportStorageError("invalid export storage key")
    root = storage_root().resolve()
    path = (root / name).resolve()
    if path.parent != root:
        raise ExportStorageError("export storage key escapes the export directory")
    return path


def save(storage_key: str, data: bytes) -> int:
    """Write the archive atomically and return its size."""
    path = path_for(storage_key)
    root = path.parent
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
    except OSError as exc:  # pragma: no cover - depends on the host filesystem
        raise ExportStorageError("export directory is not writable") from exc

    temporary = path.with_name(f".{path.name}.partial")
    try:
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise ExportStorageError("export archive could not be stored") from exc

    size = path.stat().st_size
    if size != len(data):
        path.unlink(missing_ok=True)
        raise ExportStorageError("stored export archive is incomplete")
    return size


def exists(storage_key: str) -> bool:
    try:
        return path_for(storage_key).is_file()
    except ExportStorageError:
        return False


def size_of(storage_key: str) -> int:
    try:
        return path_for(storage_key).stat().st_size
    except (ExportStorageError, OSError) as exc:
        raise ExportStorageError("export archive is missing") from exc


def read(storage_key: str) -> bytes:
    try:
        return path_for(storage_key).read_bytes()
    except (ExportStorageError, OSError) as exc:
        raise ExportStorageError("export archive is missing") from exc


def delete(storage_key: str) -> bool:
    """Remove one archive. Missing files are not an error: cleanup is idempotent."""
    try:
        path = path_for(storage_key)
    except ExportStorageError:
        return False
    try:
        path.unlink(missing_ok=True)
    except OSError:  # pragma: no cover - depends on the host filesystem
        return False
    return True
