"""Render Nextcloud album folders and reuse derivatives of unchanged photographs."""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import quote

from PIL import Image, ImageOps

IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_TIERS = ("720p", "480p")
HIGHLIGHTS = "五星精选"
# Bump when the on-disk derivative format or conversion settings change.
CACHE_VERSION = "web-gallery-1"
SIZES = {"hd": 3840, "standard": 2560, "thumb": 640}
DISPLAY_DIRS = {"hd": "hd", "standard": "images", "thumb": "thumbs"}


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _album_slug(name):
    # Keep simple names readable. Escape literal '~' too so e.g. 'A B' and
    # 'A~20B' can coexist, independently of enumeration order or cache history.
    parts = []
    for char in name:
        if char.isalnum() or char in "-_":
            parts.append(char)
        else:
            parts.extend(f"~{byte:02x}" for byte in char.encode("utf-8"))
    slug = "".join(parts)
    if slug == "photos":
        return "~album-photos"  # /photos/ belongs to images at the gallery root.
    if len(slug.encode("utf-8")) > 255:
        return "~long-" + _digest(name)
    return slug


def _copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        shutil.copyfile(source, destination)


def _date(text):
    try:
        return date.fromisoformat(str(text)[:10].replace(":", "-")).isoformat()
    except ValueError:
        return None


def _rating(value):
    return value if type(value) is int and 1 <= value <= 5 else None


def _convert(source, cache):
    with Image.open(source) as im:
        exif = im.getexif()
        orientation = exif.get(274, 1)
        full_width, full_height = im.size
        if orientation in {5, 6, 7, 8}:
            full_width, full_height = full_height, full_width
        date_taken = _date(exif.get_ifd(34665).get(36867)) or _date(exif.get(306))
        rating = _rating(exif.get(18246))
        # JPEG can downsample during decoding while preserving at least 3840px.
        scale = max(1, max(im.size) / SIZES["hd"])
        im.draft("RGB", tuple(max(1, round(v / scale)) for v in im.size))
        oriented = ImageOps.exif_transpose(im)
        if oriented.mode in {"P", "RGBA", "LA"} and (
                "A" in oriented.getbands() or "transparency" in oriented.info):
            layer = oriented.convert("RGBA")
            picture = Image.new("RGB", layer.size, "white")
            picture.paste(layer, mask=layer.getchannel("A"))
        else:
            picture = oriented.convert("RGB")
        picture.info.clear()
    info = {"width": full_width, "height": full_height, "bytes": source.stat().st_size,
            "date": date_taken, "rating": rating, "variants": {}}
    for tier, size in SIZES.items():
        picture.thumbnail((size, size), Image.Resampling.LANCZOS)
        webp = cache / (tier + ".webp")
        picture.save(webp, quality=83 if tier == "thumb" else 87, method=3)
        variant = {"width": picture.width, "height": picture.height, "bytes": webp.stat().st_size}
        if tier != "thumb":
            jpeg = cache / (tier + ".jpg")
            picture.save(jpeg, quality=87, progressive=True)
            variant["jpeg_bytes"] = jpeg.stat().st_size
        info["variants"][tier] = variant
    (cache / "info.json").write_text(json.dumps(info), encoding="utf-8")
    return info


def _cached_info(cache):
    try:
        info = json.loads((cache / "info.json").read_text(encoding="utf-8"))
        for tier in SIZES:
            variant = info["variants"][tier]
            if (cache / (tier + ".webp")).stat().st_size != variant["bytes"]:
                return None
            if tier != "thumb" and (cache / (tier + ".jpg")).stat().st_size != variant["jpeg_bytes"]:
                return None
        return info
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _photo(source, album, target, mirror, dav_url, cache_dir, revisions, ensure_source):
    relative = source.relative_to(mirror).as_posix()
    revision = revisions.get(relative)
    if revision is None:
        if ensure_source:
            ensure_source(source)
        with source.open("rb") as stream:
            revision = hashlib.file_digest(stream, "sha256").hexdigest()
    key = _digest(f"{CACHE_VERSION}\0{relative}\0{revision}")
    cache = cache_dir / key
    info = _cached_info(cache)
    if info is None:
        if ensure_source:
            ensure_source(source)
        with tempfile.TemporaryDirectory(dir=cache_dir, prefix="photo-") as tmp:
            stage = Path(tmp) / "derivatives"
            stage.mkdir()
            info = _convert(source, stage)
            if cache.exists():
                shutil.rmtree(cache)
            stage.rename(cache)
    album_path = source.relative_to(album)
    identifier = _digest(album_path.as_posix())[:20]
    filename = f"{identifier}-{key[:12]}"
    variants = {}
    for tier, directory in DISPLAY_DIRS.items():
        sizes = info["variants"][tier]
        loc = f"{directory}/{filename}.webp"
        _copy(cache / (tier + ".webp"), target / loc)
        variant = dict(src=loc, width=sizes["width"], height=sizes["height"], bytes=sizes["bytes"])
        if tier != "thumb":
            jpg = f"jpg/{tier}/{filename}.jpg"
            _copy(cache / (tier + ".jpg"), target / jpg)
            variant["download"] = dict(src=jpg, bytes=sizes["jpeg_bytes"],
                                       width=sizes["width"], height=sizes["height"], extension="jpg")
        variants[tier] = variant
    if dav_url:
        full = dav_url.rstrip("/") + "/" + quote(relative, safe="/") + "?v=" + key[:12]
    else:
        full = "full/" + filename + source.suffix.lower()
        if ensure_source:
            ensure_source(source)
        _copy(source, target / full)
    original = dict(src=full, width=info["width"], height=info["height"], bytes=info["bytes"])
    variants["full"] = {**original, "download": {**original, "extension": source.suffix.lower()[1:]}}
    folders = album_path.parts[:-1]
    taken = next((_date(part) for part in reversed(folders) if _date(part)), info["date"])
    row = {"slug": identifier, "name": source.stem, "date": taken, "rating": info["rating"],
           "variants": variants}
    return album_path, row, key


def _section(group):
    if group == (HIGHLIGHTS,):
        return "highlights", HIGHLIGHTS
    if not group:
        return "photos", "照片"
    if len(group) == 1 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", group[0]):
        return f"day-{group[0]}", group[0]
    return "section-" + _digest("/".join(group))[:16], " / ".join(group)


def _group(path):
    parts = path.parts[:-1]
    if len(parts) == 2 and parts[0] == HIGHLIGHTS and _date(parts[1]) == parts[1]:
        return (HIGHLIGHTS,)
    return parts


def _media_count(photos, videos, *, compact=False):
    counts = []
    if photos:
        counts.append(f"{photos} 张" if compact and not videos else f"{photos} 张照片")
    if videos:
        counts.append(f"{videos} 段视频")
    return " · ".join(counts)


def _video_card(video):
    name = html.escape(video["name"])
    sources = html.escape(json.dumps(video["sources"], ensure_ascii=False, separators=(",", ":")))
    url = html.escape(video["sources"][0]["src"])
    preview = f' data-video-preview="{html.escape(video["preview"])}"' if video["preview"] else ""
    poster = f' poster="{html.escape(video["poster"])}"' if video["poster"] else ""
    size = video.get("size")
    ratio = f' style="--media-ratio: {size[0] / size[1]:.6f}"' if size else ""
    return [f'<figure class="australia-video"{ratio}>',
            f'<a class="australia-video-open" href="{url}" aria-label="播放 {name}" '
            f'data-video-title="{name}" data-video-sources="{sources}"{preview}>',
            f'<video muted loop playsinline preload="none" aria-hidden="true"{poster}></video></a>',
            f'<noscript><video class="australia-video-fallback" controls playsinline preload="none" '
            f'aria-label="{name}" src="{url}"{poster}></video></noscript>',
            f'<figcaption>{name}</figcaption>', '</figure>']


def _photo_card(photo, mixed):
    thumb = photo["variants"]["thumb"]
    w, h = thumb["width"], thumb["height"]
    name = html.escape(photo["name"])
    ratio = f' style="--media-ratio: {w / h:.6f}"' if mixed else ""
    img = f'<img src="{thumb["src"]}" alt="{name}" loading="lazy" width="{w}" height="{h}">'
    return [f'<figure class="australia-photo"{ratio}>',
            f'<a class="australia-open" data-photo="{photo["slug"]}" '
            f'href="{photo["variants"]["standard"]["src"]}" style="aspect-ratio: {w} / {h}">{img}</a>',
            f'<figcaption>{name}</figcaption>', '</figure>']


def _album_content(title, description, photos, videos, metadata):
    photo_groups = defaultdict(list)
    for path, row in photos:
        group = _group(path)
        if group[:1] == (HIGHLIGHTS,):
            row["rating"] = 5
        row["rating"] = row["rating"] or _rating(metadata.get("default_rating"))
        photo_groups[group].append((path, row))
    video_groups = defaultdict(list)
    for path, row in videos:
        video_groups[_group(path)].append((path, row))
    groups = photo_groups.keys() | video_groups.keys()
    ordered = sorted(groups, key=lambda g: (g[:1] != (HIGHLIGHTS,), tuple(p.casefold() for p in g), g))
    sections = {}
    for group in ordered:
        anchor, label = _section(group)
        if not group and video_groups[group]:
            label = "照片与视频" if photo_groups[group] else "视频"
        sections[group] = (anchor, label)
    esc = html.escape
    body = [f'<div class="australia-album" data-album-title="{esc(title, quote=True)}" markdown="1">', ""]
    if description:
        if not re.search(r"^#\s", description, re.M):
            body += [f"<h1>{esc(title)}</h1>", ""]
        body += [description, ""]
    else:
        body += [f"<h1>{esc(title)}</h1>", ""]
    body += [f'<p class="australia-intro">{_media_count(len(photos), len(videos))}</p>', ""]
    show_groups = len(groups) > 1 or ordered[0] != ()
    if show_groups:
        nav_label = "相册分组" if videos else "照片分类"
        body.append(f'<nav class="australia-dates" aria-label="{nav_label}">')
        for group in ordered:
            anchor, label = sections[group]
            count = len(photo_groups[group]) + len(video_groups[group])
            body.append(f'<a href="#{anchor}">{esc(label)} <span>{count}</span></a>')
        body += ["</nav>", ""]
    sequence = metadata.get("media_order", [])
    if not isinstance(sequence, list) or not all(isinstance(item, str) for item in sequence):
        raise ValueError("media_order must be a list of album-relative file paths")
    positions = {name: i for i, name in enumerate(dict.fromkeys(sequence))}
    rows = []
    for group in ordered:
        anchor, label = sections[group]
        if show_groups:
            count = _media_count(len(photo_groups[group]), len(video_groups[group]), compact=True)
            body += [f'<h2 id="{anchor}" class="australia-day">{esc(label)} '
                     f'<span class="australia-count">{count}</span></h2>', ""]
        pictures, films = photo_groups[group], video_groups[group]
        mixed = bool(pictures and films)
        css = "australia-grid" if pictures else "australia-videos"
        if mixed:
            css += " australia-grid-mixed"
        body.append(f'<div class="{css}">')
        items = sorted(pictures + films, key=lambda item: (
            positions.get(item[0].as_posix(), len(positions)), item[0]))
        for path, row in items:
            if path.suffix.lower() == ".mp4":
                body.extend(_video_card(row))
            else:
                rows.append(row)
                body.extend(_photo_card(row, mixed))
        body += ["</div>", ""]
    body.append("</div>")
    return "\n".join(body), rows


def _stream_url(path, mirror, dav_url, revisions):
    relative = path.relative_to(mirror).as_posix()
    revision = revisions.get(relative)
    if revision is None:
        stat = path.stat()
        revision = f"{stat.st_mtime_ns}-{stat.st_ctime_ns}-{stat.st_size}"
    return dav_url.rstrip("/") + "/" + quote(relative, safe="/") + "?v=" + _digest(revision)[:12]


def _album_media(sources, directory, mirror, dav_url, revisions, media_sizes):
    images, masters = [], []
    companions = defaultdict(dict)
    for path in sources:
        stem = path.with_suffix("")
        role = stem.suffix.lower().lstrip(".")
        if path.suffix.lower() == ".mp4":
            if role in (*VIDEO_TIERS, "preview"):
                companions[stem.with_suffix("")][role] = path
            else:
                masters.append(path)
        elif path.suffix.lower() == ".jpg" and role == "poster":
            companions[stem.with_suffix("")]["poster"] = path
        else:
            images.append(path)

    if masters and not dav_url:
        raise ValueError("A public dav_url is required to stream gallery videos")

    def stream(path):
        return _stream_url(path, mirror, dav_url, revisions)

    videos = []
    for master in masters:
        parts = companions.get(master.with_suffix(""), {})
        playback = [{"label": "原画", "src": stream(master)}]
        playback.extend({"label": tier, "src": stream(parts[tier])} for tier in VIDEO_TIERS if tier in parts)
        size = media_sizes.get(master.relative_to(mirror).as_posix())
        if size is None and "poster" in parts:
            size = media_sizes.get(parts["poster"].relative_to(mirror).as_posix())
        videos.append((master.relative_to(directory), {
            "size": size,
            "name": master.stem, "sources": playback,
            "preview": stream(parts["preview"]) if "preview" in parts else None,
            "poster": stream(parts["poster"]) if "poster" in parts else None,
        }))
    return images, videos


def make_folder_gallery(mirror, output, folder, *, dav_url=None, cache_dir=None, revisions=None,
                        ensure_source=None, media_sizes=None):
    """Make one gallery card per album folder and one section per nested photo folder.

    In a remote mirror an image may be a placeholder. Materialize it on cache miss
    only; the converter records all dimensions, dates and sizes needed by later runs.
    """
    # The sync CLI can be invoked either directly or as a Python package.
    if __package__:
        from .sync_nextcloud import frontmatter, heading, write_markdown
    else:
        from sync_nextcloud import frontmatter, heading, write_markdown
    if cache_dir is None:
        with tempfile.TemporaryDirectory() as tmp:
            return make_folder_gallery(mirror, output, folder, dav_url=dav_url, cache_dir=Path(tmp),
                                       revisions=revisions, ensure_source=ensure_source, media_sizes=media_sizes)
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(exist_ok=True, parents=True)
    base = mirror / folder
    directories = [(d, d.name) for d in sorted(base.iterdir()) if d.is_dir() and not d.name.startswith(".")]
    media_types = IMAGE_TYPES | {".mp4"}
    revisions = revisions or {}
    media_sizes = media_sizes or {}
    if any(p.is_file() and not p.name.startswith(".") and p.suffix.lower() in media_types
           for p in base.iterdir()):
        directories.insert(0, (base, "photos"))
    albums, cached = [], set()
    for directory, name in directories:
        items = directory.iterdir() if directory == base else directory.rglob("*")
        sources = sorted(p for p in items if p.is_file() and p.suffix.lower() in media_types
                         and all(not s.startswith(".") for s in p.relative_to(directory).parts))
        images, videos = _album_media(sources, directory, mirror, dav_url, revisions, media_sizes)
        if not images and not videos:
            continue
        album_slug = "photos" if directory == base else _album_slug(name)
        desc = directory / "index.md"
        meta, description = frontmatter(desc.read_text(encoding="utf-8")) if desc.is_file() else ({}, "")
        title = str(meta.get("title") or heading(description, name))
        target = output / album_slug
        photos = []
        cover = None

        def convert(source):
            return _photo(source, directory, target, mirror, dav_url, cache_dir, revisions, ensure_source)

        with ThreadPoolExecutor(max_workers=3) as pool:
            for path, row, key in pool.map(convert, images):
                photos.append((path, row))
                cached.add(key)
                if path.as_posix() == str(meta.get("cover", "")):
                    cover = Path(row["variants"]["thumb"]["src"]).name
        body, rows = _album_content(title, description, photos, videos, meta)
        write_markdown(target / "index.md", {"title": title, "render_macros": False,
                       "nextcloud_content": True, "glightbox": False, "comments": False,
                       "hide": ["toc"]}, body)
        (target / "quality.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")),
                                               encoding="utf-8")
        if not cover and rows:
            cover = Path(rows[0]["variants"]["thumb"]["src"]).name
        poster = next((row["poster"] for _, row in videos if row["poster"]), None)
        albums.append(dict(title=title, slug=album_slug, count=len(rows), videos=len(videos),
                           cover=cover, poster=poster))
    for old in cache_dir.iterdir():
        if old.is_dir() and re.fullmatch(r"[0-9a-f]{64}", old.name) and old.name not in cached:
            shutil.rmtree(old)
    return albums
