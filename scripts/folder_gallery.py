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


def _album_content(title, description, photos, metadata):
    groups = defaultdict(list)
    for path, row in photos:
        parts = path.parts[:-1]
        if parts[:1] == (HIGHLIGHTS,):
            row["rating"] = 5
            # A date subfolder within the highlights preserves the capture date.
            if len(parts) == 2 and _date(parts[1]) == parts[1]:
                parts = (HIGHLIGHTS,)
        row["rating"] = row["rating"] or _rating(metadata.get("default_rating"))
        groups[parts].append(row)
    ordered = sorted(groups, key=lambda g: (g[:1] != (HIGHLIGHTS,), tuple(p.casefold() for p in g), g))
    esc = html.escape
    body = [f'<div class="australia-album" data-album-title="{esc(title, quote=True)}" markdown="1">', ""]
    if description:
        if not re.search(r"^#\s", description, re.M):
            body += [f"<h1>{esc(title)}</h1>", ""]
        body += [description, ""]
    else:
        body += [f"<h1>{esc(title)}</h1>", ""]
    body += [f'<p class="australia-intro">{len(photos)} 张照片</p>', ""]
    show_groups = len(groups) > 1 or ordered[0] != ()
    if show_groups:
        body.append('<nav class="australia-dates" aria-label="照片分类">')
        for group in ordered:
            anchor, label = _section(group)
            body.append(f'<a href="#{anchor}">{esc(label)} <span>{len(groups[group])}</span></a>')
        body += ["</nav>", ""]
    rows = []
    for group in ordered:
        anchor, label = _section(group)
        if show_groups:
            body += [f'<h2 id="{anchor}" class="australia-day">{esc(label)} '
                     f'<span class="australia-count">{len(groups[group])} 张</span></h2>', ""]
        body.append('<div class="australia-grid">')
        for row in groups[group]:
            rows.append(row)
            thumb = row["variants"]["thumb"]
            w, h = thumb["width"], thumb["height"]
            name = esc(row["name"])
            img = f'<img src="{thumb["src"]}" alt="{name}" loading="lazy" width="{w}" height="{h}">'
            body += ['<figure class="australia-photo">',
                     f'<a class="australia-open" data-photo="{row["slug"]}" '
                     f'href="{row["variants"]["standard"]["src"]}" style="aspect-ratio: {w} / {h}">{img}</a>',
                     f'<figcaption>{name}</figcaption>', '</figure>']
        body += ["</div>", ""]
    body.append("</div>")
    return "\n".join(body), rows


def make_folder_gallery(mirror, output, folder, *, dav_url=None, cache_dir=None, revisions=None,
                        ensure_source=None):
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
                                       revisions=revisions, ensure_source=ensure_source)
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(exist_ok=True, parents=True)
    base = mirror / folder
    directories = [(d, d.name) for d in sorted(base.iterdir()) if d.is_dir() and not d.name.startswith(".")]
    if any(p.is_file() and not p.name.startswith(".") and p.suffix.lower() in IMAGE_TYPES
           for p in base.iterdir()):
        directories.insert(0, (base, "photos"))
    albums, cached = [], set()
    for directory, name in directories:
        items = directory.iterdir() if directory == base else directory.rglob("*")
        sources = sorted(p for p in items if p.is_file() and p.suffix.lower() in IMAGE_TYPES
                         and all(not s.startswith(".") for s in p.relative_to(directory).parts))
        if not sources:
            continue
        album_slug = "photos" if directory == base else _album_slug(name)
        desc = directory / "index.md"
        meta, description = frontmatter(desc.read_text(encoding="utf-8")) if desc.is_file() else ({}, "")
        title = str(meta.get("title") or heading(description, name))
        target = output / album_slug
        photos = []
        cover = None

        def convert(source):
            return _photo(source, directory, target, mirror, dav_url, cache_dir, revisions or {}, ensure_source)

        with ThreadPoolExecutor(max_workers=3) as pool:
            for path, row, key in pool.map(convert, sources):
                photos.append((path, row))
                cached.add(key)
                if path.as_posix() == str(meta.get("cover", "")):
                    cover = Path(row["variants"]["thumb"]["src"]).name
        body, rows = _album_content(title, description, photos, meta)
        write_markdown(target / "index.md", {"title": title, "render_macros": False,
                       "nextcloud_content": True, "glightbox": False, "comments": False,
                       "hide": ["toc"]}, body)
        (target / "quality.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")),
                                               encoding="utf-8")
        albums.append(dict(title=title, slug=album_slug, count=len(rows),
                           cover=cover or Path(rows[0]["variants"]["thumb"]["src"]).name))
    for old in cache_dir.iterdir():
        if old.is_dir() and re.fullmatch(r"[0-9a-f]{64}", old.name) and old.name not in cached:
            shutil.rmtree(old)
    return albums
