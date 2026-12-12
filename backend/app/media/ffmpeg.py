"""Run ffmpeg and ffprobe as subprocesses with a time limit. Arguments are passed as a list,
never through a shell, and text for speech is passed in a file, never in the filter string."""

from __future__ import annotations

import asyncio
import functools
import shutil
import subprocess

from app.core.config import get_settings
from app.media.storage import MediaError


def ffmpeg_available() -> bool:
    return shutil.which(get_settings().ffmpeg_path) is not None


@functools.lru_cache
def _filters() -> str:
    try:
        out = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [get_settings().ffmpeg_path, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout


def has_filter(name: str) -> bool:
    return any(line.split()[1:2] == [name] for line in _filters().splitlines() if line.strip())


async def run(
    args: list[str],
    *,
    limit_seconds: float | None = None,
    binary: str | None = None,
    cwd: str | None = None,
) -> str:
    settings = get_settings()
    exe = binary or settings.ffmpeg_path
    if shutil.which(exe) is None:
        raise MediaError(f"{exe} is not installed on this server")
    proc = await asyncio.create_subprocess_exec(
        exe,
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        stdin=asyncio.subprocess.DEVNULL,
        cwd=cwd,
    )
    try:
        out, err = await asyncio.wait_for(
            proc.communicate(), timeout=limit_seconds or settings.media_timeout_seconds
        )
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise MediaError(f"{exe} took too long and was stopped") from None
    if proc.returncode != 0:
        tail = err.decode(errors="replace").strip().splitlines()[-3:]
        raise MediaError(f"{exe} failed: " + " | ".join(tail))
    return out.decode(errors="replace")


async def probe_duration(path: str) -> float:
    out = await run(
        ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        binary=get_settings().ffprobe_path,
        limit_seconds=60,
    )
    try:
        return float(out.strip())
    except ValueError as exc:
        raise MediaError("Couldn't read the media file's length") from exc
