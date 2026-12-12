#!/usr/bin/env python3
"""Build website content from a dedicated, read-only Nextcloud public share.

Only the configured published blog/gallery folders are read. Source files are
never committed. A failed or changing snapshot aborts before publication.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime
from email.utils import parsedate_to_datetime
import hashlib
import html
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import xml.etree.ElementTree as ET

import yaml
from PIL import Image

IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
FILE_TYPES = IMAGE_TYPES | {".md", ".pdf"}
MAX_FILE_BYTES = 40 * 1024 * 1024
MAX_TOTAL_BYTES = 16 * 1024 ** 3
MAX_FILES = 2000
DAV = "{DAV:}"
PHOTOS_SIZE = "{http://nextcloud.org/ns}metadata-photos-size"


@dataclass(frozen=True)
class Entry:
    path: str
    etag: str
    size: int
    modified: str
    created: str = ""
    dimensions: tuple[int, int] | None = None


def safe_path(value: str) -> str:
    p = PurePosixPath(value)
    if not value or p.is_absolute() or any(x in {"", ".", ".."} for x in value.split("/")):
        raise ValueError("Unsafe content path")
    if "\\" in value or any(ord(x) < 32 for x in value):
        raise ValueError("Unsafe content path")
    return p.as_posix()


def visible(path: str) -> bool:
    return all(not part.startswith(".") or part.startswith(".attachments.")
               for part in PurePosixPath(path).parts)


def gallery_video(path: str, gallery_folder: str | None) -> bool:
    return (gallery_folder is not None and path.startswith(gallery_folder + "/")
            and path.lower().endswith(".mp4"))


def dav_dimensions(prop):
    size = prop.find(PHOTOS_SIZE)
    if size is None:
        return None
    try:
        width = int(size.findtext("width", ""))
        height = int(size.findtext("height", ""))
    except ValueError:
        return None
    return (width, height) if width > 0 and height > 0 else None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected redirect from Nextcloud; check the configured DAV URL")


class DavSource:
    def __init__(self, config):
        url = config["dav_url"].rstrip("/") + "/"
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.username or parsed.query or parsed.fragment:
            raise ValueError("dav_url must be an HTTPS URL without credentials or query")
        self.base = url
        self.origin = (parsed.scheme, parsed.netloc)
        self.root = unquote(parsed.path)
        self.opener = build_opener(NoRedirect())

    def request(self, path, method="GET", etag=None):
        safe_path(path)
        headers = {"X-Requested-With": "XMLHttpRequest",
                   "User-Agent": "XiaoFan-Website-Content-Sync/1.0"}
        if method == "PROPFIND":
            headers.update({"Depth": "1", "Content-Type": "application/xml"})
        if etag:
            headers["If-Match"] = etag
        body = (b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:" xmlns:nc="http://nextcloud.org/ns"><d:prop>'
                b'<d:resourcetype/><d:getetag/><d:getcontentlength/>'
                b'<d:getlastmodified/><d:creationdate/><nc:metadata-photos-size/></d:prop></d:propfind>') if method == "PROPFIND" else None
        request = Request(self.base + quote(path, safe="/"), data=body,
                          headers=headers, method=method)
        for attempt in range(3):
            try:
                with self.opener.open(request, timeout=40) as response:
                    if method == "PROPFIND" and response.status != 207:
                        raise ValueError("Nextcloud did not return a DAV directory listing")
                    data = response.read(MAX_FILE_BYTES + 1)
                    if len(data) > MAX_FILE_BYTES:
                        raise ValueError("Nextcloud response exceeds the size limit")
                    return data
            except (HTTPError, URLError, TimeoutError) as exc:
                if isinstance(exc, HTTPError) and exc.code < 500:
                    raise RuntimeError(f"Nextcloud {method} failed (HTTP {exc.code})") from None
                if attempt == 2:
                    raise RuntimeError("Nextcloud is unavailable; the published website is unchanged") from None
                time.sleep(2 ** attempt)
        raise AssertionError("unreachable")

    def children(self, path):
        data = self.request(path, "PROPFIND")
        if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
            raise ValueError("Unexpected XML declaration")
        root = ET.fromstring(data)
        if root.tag != DAV + "multistatus":
            raise ValueError("Invalid DAV response")
        found_self = False
        children = []
        for item in root.findall(DAV + "response"):
            href = item.findtext(DAV + "href") or ""
            parsed = urlsplit(href)
            if parsed.netloc and (parsed.scheme, parsed.netloc) != self.origin:
                raise ValueError("DAV response points to another server")
            decoded = unquote(parsed.path)
            if not decoded.startswith(self.root):
                raise ValueError("DAV response points outside the published share")
            rel = decoded[len(self.root):].rstrip("/")
            safe_path(rel)
            prop = None
            for status in item.findall(DAV + "propstat"):
                if " 200 " in (status.findtext(DAV + "status") or ""):
                    prop = status.find(DAV + "prop")
                    break
            if prop is None:
                raise ValueError("Could not read properties for a published file")
            folder = prop.find(f"{DAV}resourcetype/{DAV}collection") is not None
            if rel == path:
                if not folder:
                    raise ValueError("A configured content folder is not a directory")
                found_self = True
                continue
            if str(PurePosixPath(rel).parent) != path:
                raise ValueError("DAV returned an unexpected descendant")
            children.append((rel, folder, prop))
        if not found_self:
            raise ValueError("DAV listing is incomplete")
        return children

    def scan(self, folders, *, gallery_folder=None):
        files = {}
        visited = set()
        total_size = 0
        queue = list(folders)
        while queue:
            directory = queue.pop()
            if directory in visited or len(visited) > MAX_FILES:
                raise ValueError("Too many or duplicate directories")
            if len(PurePosixPath(directory).parts) > 12:
                raise ValueError("Content folder nesting exceeds the limit")
            visited.add(directory)
            for path, folder, prop in self.children(directory):
                if not visible(path):
                    continue
                if folder:
                    queue.append(path)
                else:
                    video = gallery_video(path, gallery_folder)
                    if not video and PurePosixPath(path).suffix.lower() not in FILE_TYPES:
                        continue
                    etag = prop.findtext(DAV + "getetag") or ""
                    size = int(prop.findtext(DAV + "getcontentlength") or "-1")
                    if not etag or size < 0 or (not video and size > MAX_FILE_BYTES):
                        raise ValueError("Missing file metadata or oversized file")
                    if path in files:
                        raise ValueError("Duplicate file in DAV response")
                    dimensions = dav_dimensions(prop) if video or path.lower().endswith(".poster.jpg") else None
                    files[path] = Entry(path, etag, size, prop.findtext(DAV + "getlastmodified") or "",
                                        prop.findtext(DAV + "creationdate") or "", dimensions)
                    if not video:
                        total_size += size
                    if len(files) > MAX_FILES or total_size > MAX_TOTAL_BYTES:
                        raise ValueError("Published content exceeds the configured size limit")
        return files

    def download(self, entry):
        data = self.request(entry.path, etag=entry.etag)
        if len(data) != entry.size:
            raise ValueError("File size changed during download")
        return data


class LocalSource:
    """Read a local published root, including for offline builds and tests."""
    def __init__(self, root):
        self.root = Path(root)

    def scan(self, folders, *, gallery_folder=None):
        entries = {}
        for folder in folders:
            base = self.root / safe_path(folder)
            if not base.is_dir():
                raise ValueError(f"Required folder is missing: {folder}")
            for p in sorted(base.rglob("*")):
                if p.is_symlink():
                    raise ValueError("Symlinks are not supported")
                rel = p.relative_to(self.root).as_posix()
                if not p.is_file() or not visible(rel):
                    continue
                video = gallery_video(rel, gallery_folder)
                if not video and p.suffix.lower() not in FILE_TYPES:
                    continue
                stat = p.stat()
                if video:
                    digest = f"{stat.st_mtime_ns}-{stat.st_ctime_ns}-{stat.st_size}"
                else:
                    with p.open("rb") as stream:
                        digest = hashlib.file_digest(stream, "sha256").hexdigest()
                dimensions = None
                if p.name.lower().endswith(".poster.jpg"):
                    try:
                        with Image.open(p) as poster:
                            width, height = poster.size
                            dimensions = (height, width) if poster.getexif().get(274) in {5, 6, 7, 8} else (width, height)
                    except OSError:
                        pass
                entries[rel] = Entry(rel, digest, stat.st_size,
                                     datetime.fromtimestamp(stat.st_mtime).isoformat(), dimensions=dimensions)
        return entries

    def download(self, entry):
        return (self.root / safe_path(entry.path)).read_bytes()


def fingerprint(entries, folders):
    payload = {"format": 3, "folders": folders,
               "files": [[e.path, e.etag, e.size, e.dimensions]
                         for e in sorted(entries.values(), key=lambda e: e.path)]}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def frontmatter(text):
    text = text.lstrip("\ufeff")
    meta = {}
    if text.startswith("---\n"):
        match = re.match(r"^---\n(.*?)\n---(?:\n|$)", text, re.S)
        if not match:
            raise ValueError("Unclosed article metadata")
        meta = yaml.safe_load(match.group(1)) or {}
        if not isinstance(meta, dict):
            raise ValueError("Article metadata must be a mapping")
        text = text[match.end():]
    return meta, text.strip()


def slug(value):
    value = re.sub(r"[^\w-]+", "-", value, flags=re.UNICODE).strip("-").lower()
    return value or "item"


def heading(body, fallback):
    match = re.search(r"^#\s+(.+)$", body, flags=re.M)
    return match.group(1).strip() if match else fallback


def explicit_post_date(meta, name):
    value = meta.get("date")
    if isinstance(value, dict):
        value = value.get("created")
    if value:
        return date.fromisoformat(str(value)[:10])
    match = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[-_ ]|$)", name)
    return date.fromisoformat(match.group(1)) if match else None


def file_date(entry):
    if entry.created:
        return datetime.fromisoformat(entry.created).date()
    try:
        return datetime.fromisoformat(entry.modified).date()
    except ValueError:
        return parsedate_to_datetime(entry.modified).date()


def write_markdown(path, meta, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
                    + "---\n\n" + body.rstrip() + "\n", encoding="utf-8")


def make_blog(mirror, output, entries, folder):
    if __package__:
        from .blog_paths import blog_segment
    else:
        from blog_paths import blog_segment

    base = mirror / folder
    articles = []
    assets = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(base)
        if path.suffix.lower() == ".md":
            if not any(part.startswith(".") for part in relative.parts):
                articles.append(relative)
        else:
            assets.append(relative)

    # Retain the original paths so links to images, PDFs and other posts
    # still resolve in MkDocs even though a post's public permalink differs.
    article_dirs = {path.parent for path in articles}
    for relative in assets:
        if any(parent in article_dirs for parent in relative.parents):
            dest = output / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(base / relative, dest)

    routes = set()
    for relative in articles:
        article = base / relative
        entry = entries[article.relative_to(mirror).as_posix()]
        meta, body = frontmatter(article.read_text(encoding="utf-8"))
        if meta.get("draft"):
            raise ValueError("Move drafts out of the public Published folder before syncing")

        # Dated first-level article folders historically accepted any manuscript
        # filename. In a category, each loose .md always keeps its own route.
        dated_article_folder = len(relative.parts) == 2 and explicit_post_date({}, relative.parent.name)
        folder_post = (relative.name == "index.md" and len(relative.parts) > 1) or dated_article_folder
        post_path = relative.parent if folder_post else relative.with_suffix("")
        groups = post_path.parent.parts
        identifier = post_path.name
        date_prefix = explicit_post_date(meta, identifier)
        components = [blog_segment(part) for part in post_path.parts]
        if date_prefix:
            # Established first-level dated posts used a lower-case slug.
            if not groups:
                components = [slug(identifier)]
            route = "/".join([date_prefix.strftime("%Y/%m/%d"), *components])
        else:
            route = "/".join(["articles", *components])
        if route in routes:
            raise ValueError(f"Two articles have the same URL slug: {route}")
        routes.add(route)

        title = str(meta.get("title") or heading(body, identifier))
        allowed = {k: v for k, v in meta.items() if k in {"description", "links", "tags", "pin", "readtime"}}
        categories = meta.get("categories") or []
        if isinstance(categories, str):
            categories = [categories]
        if not isinstance(categories, list) or not all(isinstance(name, str) for name in categories):
            raise ValueError(f"Expected category names in {relative}")
        inherited = [" / ".join(groups[:i]) for i in range(1, len(groups) + 1)]
        categories = list(dict.fromkeys([*inherited, *categories]))
        if categories:
            allowed["categories"] = categories
        allowed.update({"title": title, "date": {"created": date_prefix or file_date(entry)},
                        "slug": route, "render_macros": False, "nextcloud_content": True})
        if not re.search(r"^#\s", body, re.M):
            body = "# " + title + "\n\n" + body
        if "<!-- more -->" not in body:
            pieces = body.split("\n\n", 2)
            body = "\n\n".join(pieces[:2]) + "\n\n<!-- more -->\n\n" + "\n\n".join(pieces[2:])
        write_markdown(output / relative, allowed, body)
    return len(articles)


def replace_snapshot(files, backup):
    """Install all generated outputs together, restoring the previous set on failure."""
    saved = []
    installed = []
    backup.mkdir()
    try:
        for index, (new, dest) in enumerate(files):
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                old = backup / str(index)
                dest.rename(old)
                saved.append((old, dest))
            new.rename(dest)
            installed.append((dest, new))
    except BaseException:
        for dest, new in reversed(installed):
            dest.rename(new)
        for old, dest in reversed(saved):
            old.rename(dest)
        raise


def apply_snapshot(source, config, root, entries, digest):
    build = root / "build/nextcloud"
    build.mkdir(parents=True, exist_ok=True)
    folders = [config["blog_folder"], config["gallery_folder"]]
    with tempfile.TemporaryDirectory(prefix="snapshot-", dir=build) as temporary:
        stage = Path(temporary)
        mirror = stage / "source"
        for folder in folders:
            (mirror / safe_path(folder)).mkdir(parents=True)
        gallery_folder = config["gallery_folder"]
        revisions = {}
        for entry in entries.values():
            dest = mirror / safe_path(entry.path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if entry.path.startswith(gallery_folder + "/") and dest.suffix.lower() in IMAGE_TYPES | {".mp4"}:
                # Photos materialize on a derivative-cache miss. Videos and
                # matching posters remain empty placeholders in this temporary tree.
                dest.touch()
                revisions[entry.path] = json.dumps(
                    [config.get("dav_url"), entry.path, entry.etag, entry.size],
                    ensure_ascii=False, separators=(",", ":"))
            else:
                dest.write_bytes(source.download(entry))

        def ensure_source(path):
            entry = entries[path.relative_to(mirror).as_posix()]
            if path.stat().st_size == 0:
                path.write_bytes(source.download(entry))

        blog = stage / "blog"
        gallery = stage / "gallery"
        blog.mkdir()
        gallery.mkdir()
        count = make_blog(mirror, blog, entries, config["blog_folder"])
        if __package__:
            from .folder_gallery import make_folder_gallery
        else:
            from folder_gallery import make_folder_gallery
        albums = make_folder_gallery(mirror, gallery, gallery_folder, dav_url=config.get("dav_url"),
                                     cache_dir=root / "build/nextcloud-cache/gallery",
                                     revisions=revisions, ensure_source=ensure_source,
                                     media_sizes={p: e.dimensions for p, e in entries.items() if e.dimensions})
        if fingerprint(source.scan(folders, gallery_folder=gallery_folder), folders) != digest:
            raise ValueError("Nextcloud changed during sync; retry on the next run")
        intro = "# Gallery\n\nPhotographs, places, and moments.\n"
        if albums:
            intro += '\n<div class="photo-grid" markdown="1">\n\n'
            for a in albums:
                name = html.escape(a["title"]).replace("[", "&#91;").replace("]", "&#93;")
                album_path = f'albums/{quote(a["slug"])}/'
                cover_url = album_path + "thumbs/" + quote(a["cover"]) if a["cover"] else a["poster"]
                if cover_url:
                    link = f'[![{name}]({cover_url}){{ loading=lazy }}]({album_path}index.md)'
                else:
                    link = f'[{name}]({album_path}index.md){{ .gallery-video-link }}'
                counts = []
                if a["count"]:
                    counts.append(f'{a["count"]} photos')
                if a["videos"]:
                    counts.append(f'{a["videos"]} video' + ('s' if a["videos"] > 1 else ''))
                intro += (f'<figure markdown="1">\n{link}\n'
                          f'<figcaption>{html.escape(a["title"])} · {" · ".join(counts)}</figcaption>\n'
                          '</figure>\n\n')
            intro += "</div>\n"
        else:
            intro += "\nNew photo collections will appear here.\n"
        (stage / "gallery-index.md").write_text(intro, encoding="utf-8")
        nav = [{"title": a["title"], "path": f'gallery/albums/{a["slug"]}/index.md'} for a in albums]
        (stage / "nav.json").write_text(json.dumps(nav, ensure_ascii=False), encoding="utf-8")
        (stage / "digest").write_text(digest + "\n")
        replace_snapshot([(blog, root / "docs/blog/posts/nextcloud"),
                          (gallery, root / "docs/gallery/albums"),
                          (stage / "gallery-index.md", build / "gallery-index.md"),
                          (stage / "nav.json", build / "nav.json"),
                          (stage / "digest", root / "docs/nextcloud-content.sha256")],
                         stage / "previous")
    return count, len(albums)


def prepare(source, config, root, previous="", skip_unchanged=False, check_only=False,
            expected_digest=None):
    folders = [safe_path(config["blog_folder"]), safe_path(config["gallery_folder"])]
    entries = source.scan(folders, gallery_folder=folders[1])
    digest = fingerprint(entries, folders)
    if expected_digest and digest != expected_digest:
        raise ValueError("Nextcloud changed since the initial check; retry on the next run")
    changed = not skip_unchanged or digest != previous.strip()
    if changed and not check_only:
        posts, albums = apply_snapshot(source, config, root, entries, digest)
        print(f"Prepared {posts} Nextcloud posts and {albums} gallery albums.")
    return changed, digest


def sync(source, config, root, previous="", skip_unchanged=False):
    changed, _ = prepare(source, config, root, previous, skip_unchanged)
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--local-source", type=Path, help="Offline fixture directory")
    parser.add_argument("--previous-hash", type=Path)
    parser.add_argument("--skip-unchanged", action="store_true")
    parser.add_argument("--check-only", action="store_true",
                        help="List published files and return the digest without downloading photos")
    parser.add_argument("--expected-digest", help="Require the snapshot seen by the preflight check")
    args = parser.parse_args()
    config = json.loads((args.root / "config/nextcloud.json").read_text(encoding="utf-8"))
    source = LocalSource(args.local_source) if args.local_source else DavSource(config)
    previous = args.previous_hash.read_text().strip() if args.previous_hash and args.previous_hash.exists() else ""
    changed, digest = prepare(source, config, args.root, previous, args.skip_unchanged,
                              args.check_only, args.expected_digest)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            out.write(f"changed={'true' if changed else 'false'}\n")
            out.write(f"digest={digest}\n")
    print(f"Content fingerprint: {digest}")
    if not changed:
        print("Published content is unchanged; deployment skipped.")


if __name__ == "__main__":
    main()

