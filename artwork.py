"""Generate a single landscape image. Only Plex's first episode is eligible."""

import io
import os
import random
import subprocess
from pathlib import Path
from PIL import Image, ImageStat, ImageOps


def prepare(raw, minimum=1, warnings=None):
    with Image.open(io.BytesIO(raw)) as image:
        if (
            image.width < minimum
            or (warnings is None and image.width / image.height < 1.25)
            or image.width * image.height > 40_000_000
        ):
            return None
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((3840, 2160))
        sample = image.resize((64, 36)).convert("L")
        stats = ImageStat.Stat(sample)
        issues = []
        if image.width / image.height < 1.25:
            issues.append("Narrow aspect ratio")
        if stats.mean[0] <= 24:
            issues.append("Very dark")
        if stats.mean[0] >= 246:
            issues.append("Very bright")
        if stats.stddev[0] < 10:
            issues.append("Low contrast")
        if warnings is None and issues:
            return None
        if warnings is not None:
            warnings.extend(issues)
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


def generate(episode, thumbnail, minimum, report=lambda msg: None, stamp=None):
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
                seconds = round(random.uniform(0.2, 0.8) * duration, 3)
                raw = frame(path, seconds)
                if result := prepare(raw):
                    report("Extracted video frame")
                    if stamp is not None:
                        stamp.update(seconds=seconds, mode="random")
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


def sample(
    episode, seconds=None, excluded=(), hashes=(), segment=(0.18, 0.84), warnings=None
):
    for media in episode.get("Media", []):
        for part in media.get("Part", [])[:1]:
            path = Path(part.get("file") or "")
            length = (
                part.get("duration")
                or media.get("duration")
                or episode.get("duration")
                or 0
            ) / 1000
            if not length or not path.is_absolute() or not path.is_file():
                continue
            if seconds is not None and not 0 <= seconds < length:
                raise ValueError("Timestamp outside the first episode.")
            for _ in range(8 if seconds is None else 1):
                t = (
                    seconds
                    if seconds is not None
                    else int(length * random.uniform(*segment))
                )
                if seconds is None and any(
                    abs(t - x) < min(5, length / 50) for x in excluded
                ):
                    continue
                try:
                    raw = prepare(
                        frame(path, t),
                        warnings=(
                            (warnings if warnings is not None else [])
                            if seconds is not None
                            else None
                        ),
                    )
                except subprocess.TimeoutExpired:
                    raise ValueError("Frame extraction timed out.") from None
                except (OSError, subprocess.SubprocessError):
                    raise ValueError(
                        "Frame decoding failed. Try a different timestamp."
                    ) from None
                if not raw and seconds is not None:
                    raise ValueError("Frame exceeds image size limit.")
                if not raw:
                    continue
                with Image.open(io.BytesIO(raw)) as im:
                    pixels = list(im.convert("L").resize((9, 8)).tobytes())
                fingerprint = int(
                    "".join(
                        str(int(a > b))
                        for i, (a, b) in enumerate(zip(pixels, pixels[1:]))
                        if i % 9 != 8
                    ),
                    2,
                )
                if any((fingerprint ^ h).bit_count() < 9 for h in hashes):
                    continue
                return raw, t, fingerprint
            raise ValueError("No usable distinct frame. Try another timestamp.")
    raise ValueError("No readable first episode with duration.")
