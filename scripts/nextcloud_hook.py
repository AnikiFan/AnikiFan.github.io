"""Add generated photo albums to navigation and hide GitHub edit links."""
import json
from pathlib import Path

from mkdocs.plugins import event_priority


def on_config(config):
    manifest = Path(__file__).resolve().parents[1] / "build/nextcloud/nav.json"
    if manifest.exists():
        albums = json.loads(manifest.read_text(encoding="utf-8"))
        for section in config.nav:
            if isinstance(section, dict) and "Gallery" in section:
                section["Gallery"].extend({album["title"]: album["path"]} for album in albums)
    return config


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

