"""Create external gallery video renditions beside an existing full-resolution MP4."""

import argparse
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess
import tempfile


def dimensions_and_duration(source):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "V:0", "-show_streams", "-show_format",
         "-of", "json", str(source)], check=True, capture_output=True, text=True,
    )
    info = json.loads(result.stdout)
    if not info["streams"]:
        raise ValueError(f"No video stream in {source.name}")
    stream = info["streams"][0]
    width, height = stream["width"], stream["height"]
    sar = stream.get("sample_aspect_ratio", "1:1")
    if sar not in ("0:1", "N/A"):
        width *= Fraction(sar.replace(":", "/"))
    rotation = next((side["rotation"] for side in stream.get("side_data_list", [])
                     if "rotation" in side), 0)
    if rotation % 180 == 90:
        width, height = height, width
    duration = float(stream.get("duration", info["format"].get("duration", 0)))
    if width <= 0 or height <= 0 or not math.isfinite(duration) or duration <= 0:
        raise ValueError(f"Invalid video geometry or duration in {source.name}")
    return width, height, duration


def scaled_size(width, height, factor):
    # H.264 4:2:0 requires even dimensions. Preserve the displayed aspect ratio.
    return tuple(max(2, 2 * round(length * factor / 2)) for length in (width, height))


def encode(source, destination, size, *, encoder, bitrate, preview_start=None):
    width, height = size
    args = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-filter_threads", "2"]
    if preview_start is not None:
        args += ["-ss", str(preview_start)]
    args += ["-threads", "4", "-i", str(source), "-map", "0:V:0"]
    filters = [f"scale={width}:{height}:flags=lanczos", "setsar=1"]
    if preview_start is None:
        args += ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "128k"]
    else:
        filters.insert(0, "fps=16")
        args += ["-an", "-t", "5"]
    args += ["-vf", ",".join(filters), "-c:v", encoder, "-pix_fmt", "yuv420p"]
    if encoder == "h264_nvenc":
        args += ["-preset", "p5", "-tune", "hq", "-rc", "vbr", "-spatial-aq", "1"]
    else:
        args += ["-preset", "medium", "-threads:v", "4"]
    args += ["-b:v", f"{bitrate}k", "-maxrate", f"{bitrate * 3 // 2}k",
             "-bufsize", f"{bitrate * 2}k", "-fps_mode", "passthrough",
             "-force_key_frames", "expr:gte(t,n_forced*2)", "-map_metadata", "-1",
             "-map_metadata:s", "-1", "-map_chapters", "-1", "-movflags", "+faststart",
             str(destination)]
    subprocess.run(args, check=True)


def prepare(source, output_dir, *, encoder="libx264", preview_start=None, replace=False):
    source = Path(source).resolve(strict=True)
    if source.suffix.lower() != ".mp4":
        raise ValueError("The gallery source must be an MP4 file")
    if encoder not in ("libx264", "h264_nvenc"):
        raise ValueError(f"Unsupported H.264 encoder: {encoder}")
    before = source.stat()
    width, height, duration = dimensions_and_duration(source)
    short_side = min(width, height)
    plans = []
    for target, bitrate in ((720, 3400), (480, 1450)):
        if target < short_side:
            size = scaled_size(width, height, target / short_side)
            plans.append((f"{source.stem}.{target}p.mp4", size, bitrate, None))
    if preview_start is None:
        preview_start = duration / 4
    if not math.isfinite(preview_start) or preview_start < 0:
        raise ValueError("Preview start must be a finite time in seconds")
    preview_start = min(preview_start, max(0, duration - 5))
    preview_size = scaled_size(width, height, min(1, 480 / max(width, height)))
    plans.append((f"{source.stem}.preview.mp4", preview_size, 330, preview_start))

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    destinations = [output_dir / name for name, *_ in plans]
    if not replace and any(path.exists() for path in destinations):
        raise FileExistsError("Renditions already exist. Use --replace to regenerate them.")
    # The gallery scanner ignores the hidden workspace and only sees closed MP4s.
    # The temporary files share the destination filesystem for atomic promotion.
    with tempfile.TemporaryDirectory(prefix=".video-", dir=output_dir) as temp:
        stage = Path(temp)
        for name, size, bitrate, start in plans:
            encode(source, stage / name, size, encoder=encoder, bitrate=bitrate, preview_start=start)
        after = source.stat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
                after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
            raise RuntimeError(f"Source changed while preparing {source.name}")
        for output in destinations:
            if replace:
                (stage / output.name).replace(output)
            else:
                output.hardlink_to(stage / output.name)
    return destinations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Original full-length gallery MP4")
    parser.add_argument("--output-dir", type=Path, help="Default: the source file's directory")
    parser.add_argument("--encoder", choices=("libx264", "h264_nvenc"), default="libx264")
    parser.add_argument("--preview-start", type=float, help="Start time of the silent clip, in seconds")
    parser.add_argument("--replace", action="store_true", help="Replace existing generated renditions")
    args = parser.parse_args()
    for output in prepare(args.source, args.output_dir or args.source.parent, encoder=args.encoder,
                          preview_start=args.preview_start, replace=args.replace):
        print(output)


if __name__ == "__main__":
    main()
