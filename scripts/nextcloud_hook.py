"""Connect the folder-based blog and gallery to MkDocs navigation."""
import json
from hashlib import sha256
from pathlib import Path, PurePosixPath

from mkdocs.plugins import event_priority
from blog_paths import category_slug


def on_config(config):
    config.plugins["material/blog"].config.categories_slugify = category_slug
    manifest = Path(__file__).resolve().parents[1] / "build/nextcloud/nav.json"
    if manifest.exists():
        albums = json.loads(manifest.read_text(encoding="utf-8"))
        for section in config.nav:
            if isinstance(section, dict) and "Gallery" in section:
                section["Gallery"].extend({album["title"]: album["path"]} for album in albums)
    return config


def on_files(files, *, config):
    # Pages omits hidden directories. Keep the source path for Markdown links,
    # while giving images pasted in Nextcloud Text a publishable destination.
    for file in files.media_files():
        path = PurePosixPath(file.src_uri)
        if path.parts[:3] != ("blog", "posts", "nextcloud"):
            continue
        if any(part.startswith(".attachments.") for part in path.parts[3:-1]):
            folder = sha256(str(path.parent).encode("utf-8")).hexdigest()[:24]
            file.dest_uri = f"blog/attachments/{folder}/{path.name}"


@event_priority(50)
def on_page_markdown(markdown, *, page, config, files):
    if page.file.src_uri == "gallery/index.md":
        listing = Path(__file__).resolve().parents[1] / "build/nextcloud/gallery-index.md"
        if listing.is_file():
            return listing.read_text(encoding="utf-8")
    return markdown


def on_page_context(context, page, config, nav):
    if page.meta.get("nextcloud_content"):
        page.edit_url = None
    return context

