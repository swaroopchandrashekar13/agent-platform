"""Make the media: voice-over, scene slides, subtitles, the video file and a thumbnail.

Everything runs on the server with free, local software: ffmpeg (with its flite speech
synthesiser) and Pillow. No paid voice or video service is called. The result is a narrated
slide video, which is honest about what it is: a clean draft the user can publish as is, or
take into their own editor.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.media import ffmpeg
from app.media.scenes import Scene
from app.media.storage import MediaError

VOICES = {
    "slt": "female, US English",
    "rms": "male, US English",
    "awb": "male, Scottish English",
    "kal": "male, US English (robotic)",
}
VIDEO_SIZE = (1920, 1080)
THUMB_SIZE = (1280, 720)
SCENE_GAP_SECONDS = 0.4
FONT_DIRS = ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", "/Library/Fonts")
PALETTES = [
    ((17, 24, 39), (37, 99, 235)),
    ((24, 24, 27), (5, 150, 105)),
    ((30, 27, 75), (217, 70, 239)),
    ((12, 74, 110), (245, 158, 11)),
]
DEMO_BANNER = "DEMO CONTENT: script written by the offline demo model"


@dataclass
class VoiceResult:
    path: Path
    durations: list[float]
    engine: str
    voice: str


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for folder in FONT_DIRS:
        path = Path(folder) / name
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=size)


def speech_text(text: str) -> str:
    # flite reads plain text; drop characters it would spell out or choke on.
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text)
    return cleaned.replace("[", " ").replace("]", " ").strip()


def voice_engines() -> dict[str, bool]:
    return {"flite": ffmpeg.ffmpeg_available() and ffmpeg.has_filter("flite"), "silent": True}


async def synthesize(scenes: list[Scene], folder: Path, *, engine: str, voice: str) -> VoiceResult:
    if not scenes:
        raise MediaError("The script has no scenes to narrate")
    if engine == "flite":
        if not voice_engines()["flite"]:
            raise MediaError(
                "This server's ffmpeg has no speech synthesiser (flite). Install an ffmpeg build "
                "with libflite, or use the 'silent' engine and add your own voice-over."
            )
        if voice not in VOICES:
            raise MediaError(f"Unknown voice '{voice}'. Choose one of: {', '.join(VOICES)}")
    elif engine != "silent":
        raise MediaError(f"Unknown voice engine '{engine}'")

    parts: list[str] = []
    durations: list[float] = []
    for i, scene in enumerate(scenes, 1):
        wav = f"voice_{i:02d}.wav"
        if engine == "flite":
            txt = folder / f"voice_{i:02d}.txt"
            txt.write_text(speech_text(scene.narration), encoding="utf-8")
            source = f"flite=textfile={txt.name}:voice={voice}"
        else:
            source = f"anullsrc=r=22050:cl=mono:d={scene.estimated_seconds}"
        await ffmpeg.run(
            ["-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", source,
             "-af", f"apad=pad_dur={SCENE_GAP_SECONDS}", "-ar", "44100", "-ac", "1", wav],
            cwd=str(folder),
        )  # fmt: skip
        durations.append(await ffmpeg.probe_duration(str(folder / wav)))
        parts.append(wav)
    listing = folder / "voice_list.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
    await ffmpeg.run(
        ["-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", listing.name, "-c", "copy", "voiceover.wav"],
        cwd=str(folder),
    )  # fmt: skip
    for p in parts:
        (folder / p).unlink(missing_ok=True)
        (folder / p.replace(".wav", ".txt")).unlink(missing_ok=True)
    listing.unlink(missing_ok=True)
    return VoiceResult(
        folder / "voiceover.wav", durations, engine, voice if engine == "flite" else ""
    )


def _wrap(draw: ImageDraw.ImageDraw, text: str, fnt, width: int) -> list[str]:
    for chars in range(60, 8, -2):
        lines = textwrap.wrap(text, chars)
        if all(draw.textlength(line, font=fnt) <= width for line in lines):
            return lines
    return textwrap.wrap(text, 8)


def _gradient(size: tuple[int, int], top: tuple, bottom: tuple) -> Image.Image:
    w, h = size
    base = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(1, h - 1)
        base.putpixel((0, y), tuple(int(top[c] * (1 - t) + bottom[c] * t) for c in range(3)))
    return base.resize(size)


def scene_slide(scene: Scene, index: int, total: int, title: str, path: Path, demo: bool) -> None:
    dark, accent = PALETTES[index % len(PALETTES)]
    img = _gradient(VIDEO_SIZE, dark, tuple(max(0, c - 8) for c in dark))
    draw = ImageDraw.Draw(img)
    w, h = VIDEO_SIZE
    draw.rectangle([0, 0, 24, h], fill=accent)
    small = font(34)
    draw.text((110, 80), f"{title[:70]}  ·  {index + 1}/{total}", font=small, fill=(180, 190, 205))
    heading = scene.heading or f"Part {index + 1}"
    big = font(84, bold=True)
    y = 220
    for line in _wrap(draw, heading, big, w - 220)[:3]:
        draw.text((110, y), line, font=big, fill=(255, 255, 255))
        y += 104
    body_text = scene.on_screen or scene.narration
    if len(body_text) > 260:
        body_text = body_text[:257].rsplit(" ", 1)[0] + "…"
    body = font(48)
    y += 40
    for line in _wrap(draw, body_text, body, w - 220)[:6]:
        draw.text((110, y), line, font=body, fill=(226, 232, 240))
        y += 66
    if demo:
        draw.rectangle([0, h - 80, w, h], fill=(180, 83, 9))
        draw.text((110, h - 62), DEMO_BANNER, font=font(36, bold=True), fill=(255, 255, 255))
    img.save(path, "PNG", optimize=True)


def _timestamp(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def subtitles(scenes: list[Scene], durations: list[float]) -> str:
    """SRT captions: each scene's narration split into short lines, timed by word count."""
    cues: list[str] = []
    start = 0.0
    for scene, duration in zip(scenes, durations, strict=True):
        words = scene.narration.split()
        chunks = [" ".join(words[i : i + 12]) for i in range(0, len(words), 12)] or [""]
        speaking = max(0.5, duration - SCENE_GAP_SECONDS)
        t = start
        for chunk in chunks:
            length = speaking * len(chunk.split()) / max(1, len(words))
            cues.append(f"{len(cues) + 1}\n{_timestamp(t)} --> {_timestamp(t + length)}\n{chunk}\n")
            t += length
        start += duration
    return "\n".join(cues)


async def render(
    folder: Path, slides: list[str], durations: list[float], *, burn_subtitles: bool
) -> Path:
    if len(slides) != len(durations) or not slides:
        raise MediaError("Slides and voice-over don't match; make the voice-over again")
    listing = folder / "slides.txt"
    lines = []
    for slide, duration in zip(slides, durations, strict=True):
        lines.append(f"file '{slide}'\nduration {duration:.3f}\n")
    lines.append(f"file '{slides[-1]}'\n")  # the concat demuxer needs the last frame twice
    listing.write_text("".join(lines), encoding="utf-8")
    video_filter = ["-vf", "format=yuv420p"]
    if burn_subtitles:
        if not ffmpeg.has_filter("subtitles"):
            raise MediaError("This server's ffmpeg can't burn in subtitles (no libass)")
        video_filter = ["-vf", "subtitles=subtitles.srt:force_style='FontSize=22',format=yuv420p"]
    await ffmpeg.run(
        ["-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", listing.name, "-i", "voiceover.wav", *video_filter, "-r", "30",
         "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-crf", "23",
         "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", "video.mp4"],
        cwd=str(folder),
    )  # fmt: skip
    listing.unlink(missing_ok=True)
    return folder / "video.mp4"


def thumbnail(title: str, subtitle: str, path: Path, *, demo: bool, style: int = 0) -> None:
    dark, accent = PALETTES[style % len(PALETTES)]
    img = _gradient(THUMB_SIZE, dark, accent)
    draw = ImageDraw.Draw(img)
    w, h = THUMB_SIZE
    draw.rectangle([0, h - 18, w, h], fill=accent)
    big = font(92, bold=True)
    lines = _wrap(draw, title or "Untitled", big, w - 140)[:3]
    if len(lines) == 3 and len(lines[2]) > 3:
        big = font(76, bold=True)
        lines = _wrap(draw, title, big, w - 140)[:3]
    line_h = big.size + 14 if hasattr(big, "size") else 100
    y = (h - line_h * len(lines)) // 2 - (30 if subtitle else 0)
    for line in lines:
        # A dark outline keeps the text readable on any part of the gradient.
        draw.text((70, y), line, font=big, fill=(255, 255, 255), stroke_width=4,
                  stroke_fill=(0, 0, 0))  # fmt: skip
        y += line_h
    if subtitle:
        draw.text((72, y + 10), subtitle[:60], font=font(42), fill=(241, 245, 249))
    if demo:
        draw.rectangle([0, 0, w, 56], fill=(180, 83, 9))
        draw.text((24, 10), "DEMO CONTENT", font=font(32, bold=True), fill=(255, 255, 255))
    img.save(path, "JPEG", quality=88, optimize=True)
