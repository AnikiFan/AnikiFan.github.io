"""Maintain resolution variants and muted previews in a synced, published gallery."""
import argparse
from collections import Counter
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from .prepare_gallery_video import prepare


SUFFIXES = (".720p.mp4", ".480p.mp4", ".preview.mp4")


def signature(path):
    if path.is_symlink() or not path.is_file():
        return None
    stat = path.stat()
    return [stat.st_ino, stat.st_size, stat.st_mtime_ns]


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def published_sources(gallery):
    def raise_error(exc):
        raise exc

    for directory, folders, names in os.walk(gallery, onerror=raise_error):
        parent = Path(directory)
        folders[:] = [n for n in folders if not n.startswith(".") and not (parent / n).is_symlink()]
        for name in names:
            lower = name.lower()
            if name.startswith(".") or not lower.endswith(".mp4") or lower.endswith(SUFFIXES):
                continue
            path = parent / name
            if path.is_file() and not path.is_symlink():
                yield path


def withdraw(path, expected, state):
    # A moved/deleted main file can leave generated clips in the public share.
    # Keep a private recovery copy and leave independently edited files alone.
    if expected is not None and signature(path) == expected:
        archive = state / "withdrawn"
        archive.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=archive, suffix="-" + path.name, delete=False) as temp:
            destination = temp.name
        shutil.move(str(path), destination)


def sync(gallery, state, encoder):
    gallery = gallery.resolve(strict=True)
    state = state.resolve()
    if not gallery.is_dir():
        raise ValueError("The gallery must be a directory")
    if state.is_relative_to(gallery):
        raise ValueError("The working directory must be outside the published gallery")
    state.mkdir(exist_ok=True, parents=True, mode=0o700)
    with (state / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        index = state / "index.json"
        records = json.loads(index.read_text(encoding="utf-8")) if index.exists() else {}
        sources = sorted(published_sources(gallery))
        names = Counter(p.with_suffix("") for p in sources)
        active = {str(p.relative_to(gallery)) for p in sources}
        errors = []
        # Retire previous names before processing a new spelling of the same main file.
        for key in sorted(records.keys() - active):
            parent = (gallery / key).parent
            if parent.resolve() == parent and parent.is_relative_to(gallery):
                for name, stamp in records[key]["outputs"].items():
                    withdraw(parent / name, stamp, state)
            del records[key]
            save(index, records)
        for source in sources:
            key = str(source.relative_to(gallery))
            try:
                if names[source.with_suffix("")] > 1:
                    raise ValueError("Two MP4 filenames share the same stem")
                before = signature(source)
                previous = records.get(key, {})
                outputs = previous.get("outputs", {})
                if before and before == previous.get("source") and outputs and all(
                    signature(source.with_name(n)) == v for n, v in outputs.items()
                ):
                    continue
                with tempfile.TemporaryDirectory(dir=state) as tmp:
                    files = prepare(source, tmp, encoder=encoder)
                    if signature(source) != before or not before:
                        raise RuntimeError("Source changed during conversion")
                    new_outputs = {}
                    for file in files:
                        target = source.with_name(file.name)
                        if file.stat().st_dev == target.parent.stat().st_dev:
                            os.replace(file, target)
                        else:
                            with tempfile.TemporaryDirectory(dir=target.parent, prefix=".gallery-") as staging:
                                staged = Path(staging) / file.name
                                shutil.copyfile(file, staged)
                                os.replace(staged, target)
                        new_outputs[target.name] = signature(target)
                    for name in outputs.keys() - new_outputs.keys():
                        withdraw(source.with_name(name), outputs[name], state)
                records[key] = {"source": before, "outputs": new_outputs}
                save(index, records)
                print(f"Updated {key}", flush=True)
            except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
                errors.append(key)
                print(f"{key}: {exc}", file=sys.stderr)
        return not errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gallery", type=Path)
    parser.add_argument("state", type=Path)
    parser.add_argument("--encoder", choices=("libx264", "h264_nvenc"), default="libx264")
    args = parser.parse_args()
    return 0 if sync(args.gallery, args.state, args.encoder) else 1


if __name__ == "__main__":
    raise SystemExit(main())
