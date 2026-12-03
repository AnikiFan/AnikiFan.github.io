"""Stable URL components derived from a blog's folder names."""
from hashlib import sha256


def blog_segment(name):
    """Preserve readable Unicode names and keep special characters distinct."""
    parts = []
    for char in name:
        if char.isalnum() or char in "-_":
            parts.append(char)
        else:
            parts.extend(f"~{byte:02x}" for byte in char.encode("utf-8"))
    slug = "".join(parts)
    if not slug or slug in {"index", "README"}:
        # Both index.md and README.md generate the parent directory's URL.
        return "~" + (slug or "empty")
    if len(slug.encode("utf-8")) > 248:
        return "~long-" + sha256(name.encode("utf-8")).hexdigest()
    return slug


def category_slug(name, separator):
    """Build URLs for Material's category views, including nested folders."""
    segments = []
    for part in name.split(" / "):
        # These two pre-existing category links used Material's lowercase URLs.
        if part in {"Holidays", "Test"}:
            segments.append(part.lower())
        elif part in {"holidays", "test"}:
            segments.append("~" + part)
        else:
            segments.append(blog_segment(part))
    return "/".join(segments)
