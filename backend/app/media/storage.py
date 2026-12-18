"""Media files on disk: one folder per user and video, never outside TRACEFORGE_MEDIA_ROOT."""

from __future__ import annotations

import hashlib
import shutil
import uuid
from pathlib import Path

from app.core.config import get_settings


class MediaError(Exception):
    """A media step failed in an expected way. Safe to show the user."""


def media_root() -> Path:
    root = Path(get_settings().media_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def video_dir(owner_id: uuid.UUID, video_id: uuid.UUID) -> Path:
    path = media_root() / str(owner_id) / str(video_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def relative(path: Path) -> str:
    return str(path.resolve().relative_to(media_root()))


def resolve(rel: str) -> Path:
    """Turn a stored relative path back into a file path, refusing anything outside the root."""
    root = media_root()
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise MediaError("Media path is outside the media folder")
    return path


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def user_usage_bytes(owner_id: uuid.UUID) -> int:
    folder = media_root() / str(owner_id)
    if not folder.exists():
        return 0
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def check_quota(owner_id: uuid.UUID) -> None:
    limit = get_settings().media_max_user_bytes
    used = user_usage_bytes(owner_id)
    if used >= limit:
        raise MediaError(
            f"Your media storage is full ({used // 1_000_000} MB of {limit // 1_000_000} MB). "
            "Delete old videos to make room."
        )


def remove_video_files(owner_id: uuid.UUID, video_id: uuid.UUID) -> None:
    path = (media_root() / str(owner_id) / str(video_id)).resolve()
    if path.is_relative_to(media_root()) and path.exists():
        shutil.rmtree(path)
