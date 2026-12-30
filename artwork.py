"""Generate a single landscape image. Only Plex's first episode is eligible."""

import io
import os
import random
import subprocess
from pathlib import Path
from PIL import Image, ImageStat, ImageOps


def prepare(raw, minimum=1):
    with Image.open(io.BytesIO(raw)) as image:
        if (
            image.width < minimum
            or image.width / image.height < 1.25
            or image.width * image.height > 40_000_000
        ):
            return None
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((3840, 2160))
        sample = image.resize((64, 36)).convert("L")
        stats = ImageStat.Stat(sample)
        if not 24 < stats.mean[0] < 246 or stats.stddev[0] < 10:
            return None
        output = io.BytesIO()
        image.save(output, "JPEG", quality=94)
        return output.getvalue()


def frame(path, seconds):
    from imageio_ffmpeg import get_ffmpeg_exe

    command = [
        get_ffmpeg_exe(),
        "-v",
        "error",
        "-nostdin",
        "-protocol_whitelist",
        "file,pipe",
        "-ss",
        f"{seconds:.3f}",
        "-i",
        str(path),
        "-map",
        "0:V:0",
        "-an",
        "-sn",
        "-dn",
        "-frames:v",
        "1",
        "-c:v",
        "png",
        "-f",
        "image2pipe",
        "pipe:1",
    ]
    return subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=35,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def generate(episode, thumbnail, minimum, report=lambda msg: None):
    for media in episode.get("Media", []):
        parts = media.get("Part", [])
        if not parts:
            continue
        part = parts[0]
        path = Path(part.get("file") or "")
        duration = (
            part.get("duration")
            or media.get("duration")
            or episode.get("duration")
            or 0
        ) / 1000
        if not duration or not path.is_absolute() or not path.is_file():
            continue
        for _ in range(5):
            try:
                raw = frame(path, random.uniform(0.2, 0.8) * duration)
                if result := prepare(raw):
                    report("Extracted video frame")
                    return result
            except (
                OSError,
                ValueError,
                subprocess.SubprocessError,
                ImportError,
            ) as exc:
                report(f"Frame extraction failed ({type(exc).__name__})")
                break
    report("No usable local frame. Checking first episode thumbnail.")
    if episode.get("thumb"):
        try:
            return prepare(thumbnail(episode["thumb"]), minimum)
        except (OSError, ValueError):
            pass
    return None
