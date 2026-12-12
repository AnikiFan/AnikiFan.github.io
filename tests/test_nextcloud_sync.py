import json
import os
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote
import xml.etree.ElementTree as ET
from PIL import Image
from scripts.sync_nextcloud import DAV, DavSource, Entry, LocalSource, file_date, frontmatter, prepare, replace_snapshot, safe_path, sync


def video_links(page):
    links = []

    class Parser(HTMLParser):
        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if tag == "a" and values.get("class") == "australia-video-open":
                links.append(values)

    Parser().feed(page)
    return links


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "site"
        self.cloud = Path(self.tmp.name) / "cloud"
        self.root.mkdir()
        self.config = {"blog_folder": "博客", "gallery_folder": "图库"}
        self.post = self.cloud / "博客/2026-11-14-first/index.md"
        self.post.parent.mkdir(parents=True)
        self.post.write_text("# First post\n\nA useful observation.\n\n![Plot](plot.png)\n")
        Image.new("RGB", (100, 60), "blue").save(self.post.parent / "plot.png")
        self.album = self.cloud / "图库/Lake"
        self.album.mkdir(parents=True)
        exif = Image.Exif()
        exif[274] = 6
        exif[315] = "omit metadata from display copies"
        Image.new("RGB", (3000, 1800), "green").save(self.album / "Lake.jpg", exif=exif)
        (self.cloud / "草稿").mkdir()
        (self.cloud / "草稿/private.md").write_text("PRIVATE_DRAFT_SENTINEL")
        self.client = LocalSource(self.cloud)

    def run_sync(self, **kwargs):
        return sync(self.client, self.config, self.root, **kwargs)

    def test_blog_gallery_and_private_drafts(self):
        self.assertTrue(self.run_sync())
        post = self.root / "docs/blog/posts/nextcloud/2026-11-14-first/index.md"
        self.assertIn("created: 2026-11-14", post.read_text())
        self.assertIn("render_macros: false", post.read_text())
        self.assertTrue((post.parent / "plot.png").exists())
        self.assertNotIn("PRIVATE_DRAFT_SENTINEL", "".join(p.read_text() for p in self.root.rglob("*.md")))
        pictures = list((self.root / "docs/gallery/albums/Lake/images").glob("*.webp"))
        self.assertEqual(len(pictures), 1)
        with Image.open(pictures[0]) as image:
            self.assertLessEqual(max(image.size), 2560)
            self.assertLess(image.width, image.height)
            self.assertFalse(image.getexif())
        with Image.open(pictures[0].parent.parent / "thumbs" / pictures[0].name) as image:
            self.assertLessEqual(max(image.size), 640)
        self.assertEqual(json.loads((self.root / "build/nextcloud/nav.json").read_text())[0]["path"],
                         "gallery/albums/Lake/index.md")

    def test_nested_blog_folders_create_categories_and_stable_independent_routes(self):
        root = self.cloud / "博客"
        generated = self.root / "docs/blog/posts/nextcloud"
        groups = ("摄影", "研究/视觉")
        for category in groups:
            post = root / category / "街景" / "index.md"
            post.parent.mkdir(parents=True)
            post.write_text("# 街头的光线\n\n![街景](街头.jpg)\n")
            (post.parent / "街头.jpg").write_bytes(b"image")
        self.run_sync()
        for category in groups:
            article = generated / category / "街景/index.md"
            meta, body = frontmatter(article.read_text())
            self.assertEqual(meta["slug"], f"articles/{category}/街景")
            self.assertEqual(meta["categories"], ["摄影"] if category == "摄影" else ["研究", "研究 / 视觉"])
            self.assertEqual(meta["title"], "街头的光线")
            self.assertIn("![街景](街头.jpg)", body)
            self.assertEqual((article.parent / "街头.jpg").read_bytes(), b"image")

        path = root / "摄影/街景/index.md"
        path.write_text("# 黄昏街景\n\n更新后的正文。")
        os.utime(path, (1697328000, 1697328000))
        (root / "摄影/街景/街头.jpg").unlink()
        self.run_sync()
        meta, body = frontmatter((generated / "摄影/街景/index.md").read_text())
        self.assertEqual(meta["slug"], "articles/摄影/街景")
        self.assertEqual(meta["title"], "黄昏街景")
        self.assertFalse((generated / "摄影/街景/街头.jpg").exists())
        (root / "摄影/街景").rename(root / "街景")
        self.run_sync()
        self.assertFalse((generated / "摄影/街景/index.md").exists())
        self.assertEqual(frontmatter((generated / "街景/index.md").read_text())[0]["slug"], "articles/街景")

    def test_explicit_date_legacy_permalink_and_standalone_markdown(self):
        root = self.cloud / "博客"
        generated = self.root / "docs/blog/posts/nextcloud"
        (root / "Happy New Years.md").write_text(
            "---\ndate: 2023-12-31\nlinks: [index.md, blog/index.md]\n---\n# Happy new years eve!"
        )
        (root / "札记.md").write_text("# 札记\n\n[另见](2026-11-14-first/index.md)\n")
        self.run_sync()
        for source, route in [
            ("Happy New Years.md", "2023/12/31/happy-new-years"),
            ("2026-11-14-first/index.md", "2026/11/14/2026-11-14-first"),
            ("札记.md", "articles/札记"),
        ]:
            self.assertEqual(frontmatter((generated / source).read_text())[0]["slug"], route)
        self.assertEqual(frontmatter((generated / "Happy New Years.md").read_text())[0]["links"],
                         ["index.md", "blog/index.md"])
        self.assertIn("](2026-11-14-first/index.md)", (generated / "札记.md").read_text())

    def test_loose_file_in_category_keeps_its_route_when_siblings_change(self):
        source = self.cloud / "博客/研究"
        source.mkdir()
        (source / "第一篇.md").write_text("# 第一篇")
        generated = self.root / "docs/blog/posts/nextcloud/研究"
        for added in (False, True):
            if added:
                (source / "第二篇.md").write_text("# 第二篇")
            self.run_sync()
            first, _ = frontmatter((generated / "第一篇.md").read_text())
            self.assertEqual(first["categories"], ["研究"])
            self.assertEqual(first["slug"], "articles/研究/第一篇")
        second, _ = frontmatter((generated / "第二篇.md").read_text())
        self.assertEqual(second["categories"], ["研究"])
        self.assertEqual(second["slug"], "articles/研究/第二篇")

    def test_nested_article_does_not_change_legacy_folder_permalink(self):
        self.post.rename(self.post.with_name("article.md"))
        self.run_sync()
        path = self.root / "docs/blog/posts/nextcloud/2026-11-14-first/article.md"
        expected = "2026/11/14/2026-11-14-first"
        self.assertEqual(frontmatter(path.read_text())[0]["slug"], expected)
        child = self.post.parent / "collection/new/index.md"
        child.parent.mkdir(parents=True)
        child.write_text("# Another article\n")
        self.run_sync()
        self.assertEqual(frontmatter(path.read_text())[0]["slug"], expected)

    def test_gallery_listing_generated_outside_tracked_source(self):
        original = self.root / "docs/gallery/index.md"
        original.parent.mkdir(parents=True)
        original.write_text("# My gallery fallback")
        self.run_sync()
        self.assertEqual(original.read_text(), "# My gallery fallback")
        listing = (self.root / "build/nextcloud/gallery-index.md").read_text()
        self.assertIn("albums/Lake/index.md", listing)
        self.assertIn("Lake", listing)

    def test_external_gallery_videos_sync_by_metadata(self):
        self.config["dav_url"] = "https://cloud.example/public.php/dav/files/token/"
        day = self.album / "2026-11-23"
        day.mkdir()
        video = day / '浪 & "风"#1.MP4'
        video.write_bytes(b"private byte marker")
        poster = video.with_suffix(".poster.jpg")
        Image.new("RGB", (54, 96), "green").save(poster)
        for role in ("720p", "480p", "preview"):
            video.with_suffix(f".{role}.mp4").write_bytes(b"private byte marker")
        (self.post.parent / "private.mp4").write_bytes(b"excluded blog asset")
        (self.cloud / "草稿/private.mp4").write_bytes(b"unpublished")
        output = self.root / "docs/gallery/albums/Lake"
        original_open = Path.open
        def only_non_video(path, *args, **kwargs):
            if path.suffix.lower() == ".mp4":
                raise AssertionError(f"Read video during sync: {path.name}")
            return original_open(path, *args, **kwargs)
        with patch.object(Path, "open", only_non_video):
            with patch.object(self.client, "download", wraps=self.client.download) as download:
                changed, digest = prepare(self.client, self.config, self.root)
                self.assertTrue(changed)
                self.assertFalse(any(args[0].path.endswith(".poster.jpg") for args, _ in download.call_args_list))
            self.assertFalse(self.run_sync(previous=digest, skip_unchanged=True))
        page = (output / "index.md").read_text()
        self.assertIn('id="day-2026-11-23"', page)
        self.assertIn('1 张照片 · 1 段视频', page)
        self.assertIn('<figure class="australia-video" style="--media-ratio: 0.562500">', page)
        self.assertIn('<video muted loop playsinline preload="none"', page)
        self.assertIn('<noscript><video class="australia-video-fallback" controls playsinline preload="none"', page)
        link, = video_links(page)
        self.assertEqual(link["aria-label"], "播放 " + video.stem)
        self.assertEqual(link["data-video-title"], video.stem)
        self.assertEqual(len(json.loads((output / "quality.json").read_text())), 1)
        self.assertEqual(len(list((self.root / "build/nextcloud-cache/gallery").iterdir())), 1)
        src = link["href"]
        variants = json.loads(link["data-video-sources"])
        self.assertEqual([v["label"] for v in variants], ["原画", "720p", "480p"])
        self.assertEqual(variants[0]["src"], src)
        for tier in variants[1:]:
            self.assertIn(quote(video.with_suffix("." + tier["label"] + ".mp4").name) + "?v=", tier["src"])
        self.assertIn(quote(video.with_suffix(".preview.mp4").name) + "?v=", link["data-video-preview"])
        self.assertEqual(src.split("?")[0], self.config["dav_url"] + quote(video.relative_to(self.cloud).as_posix()))
        self.assertIn('poster="' + self.config["dav_url"] + quote(poster.relative_to(self.cloud).as_posix()), page)
        self.assertFalse(any(p.suffix.lower() == ".mp4" for p in self.root.rglob("*")))
        self.assertFalse(any(b"private byte marker" in p.read_bytes() for p in self.root.rglob("*") if p.is_file()))
        video.write_bytes(b"replacement")
        changed, digest = prepare(self.client, self.config, self.root, digest, True)
        self.assertTrue(changed)
        self.assertNotIn(src, (output / "index.md").read_text())
        films = self.cloud / "图库/Films"
        films.mkdir()
        video.rename(films / video.name)
        poster.rename(films / poster.name)
        changed, digest = prepare(self.client, self.config, self.root, digest, True)
        self.assertTrue(changed)
        self.assertNotIn("<video", (output / "index.md").read_text())
        listing = (self.root / "build/nextcloud/gallery-index.md").read_text()
        self.assertIn("Films · 1 video", listing)
        self.assertIn(self.config["dav_url"] + quote("图库/Films/" + poster.name), listing)
        fallback, = video_links((output.parent / "Films/index.md").read_text())
        self.assertNotIn("data-video-preview", fallback)
        self.assertEqual(json.loads(fallback["data-video-sources"]), [{"label": "原画", "src": fallback["href"]}])
        self.assertEqual(json.loads((output.parent / "Films/quality.json").read_text()), [])
        (films / poster.name).unlink()
        self.run_sync()
        self.assertIn("[Films](albums/Films/index.md)", (self.root / "build/nextcloud/gallery-index.md").read_text())
        (films / video.name).unlink()
        self.assertTrue(self.run_sync(previous=digest, skip_unchanged=True))
        self.assertFalse((output.parent / "Films").exists())

    def test_unmatched_video_companions_stay_out_of_album(self):
        self.config["dav_url"] = "https://cloud.example/share/"
        album = self.cloud / "图库/Short films"
        album.mkdir()
        for name in ("travel.01.720p.MP4", "travel.01.preview.mp4", "travel.01.poster.jpg"):
            (album / name).write_bytes(b"companion")
        self.run_sync()
        target = self.root / "docs/gallery/albums/Short~20films"
        self.assertFalse(target.exists())
        shoot = album / "第二天"
        shoot.mkdir()
        main = shoot / "travel.01.MP4"
        main.write_bytes(b"clip")
        independent = shoot / "travel.preview.cut.mp4"
        independent.write_bytes(b"other clip")
        self.run_sync()
        links = video_links((target / "index.md").read_text())
        self.assertEqual([a["data-video-title"] for a in links], [main.stem, independent.stem])
        self.assertTrue(all(len(json.loads(a["data-video-sources"])) == 1 for a in links))
        main.rename(album / main.name)
        self.run_sync()
        link = video_links((target / "index.md").read_text())[0]
        self.assertIn("travel.01.preview.mp4", link["data-video-preview"])
        tiers = json.loads(link["data-video-sources"])
        self.assertEqual([variant["label"] for variant in tiers], ["原画", "720p"])
        self.assertIn("travel.01.720p.MP4", tiers[1]["src"])

    def test_video_without_public_url_aborts_without_copying(self):
        (self.album / "video.mp4").write_bytes(b"example")
        with self.assertRaisesRegex(ValueError, "public dav_url"):
            self.run_sync()
        self.assertFalse(any(p.suffix.lower() == ".mp4" for p in self.root.rglob("*")))

    def test_unchanged_skip_and_stable_path_on_title_edit(self):
        self.run_sync()
        old = (self.root / "docs/nextcloud-content.sha256").read_text()
        self.assertFalse(self.run_sync(previous=old, skip_unchanged=True))
        self.post.write_text("# A revised title\n\nRevised content.\n")
        self.assertTrue(self.run_sync(previous=old, skip_unchanged=True))
        self.assertIn("Revised content", (self.root / "docs/blog/posts/nextcloud/2026-11-14-first/index.md").read_text())

    def test_deletion_preserves_existing_git_content(self):
        self.run_sync()
        existing = self.root / "docs/blog/posts/existing.md"
        existing.write_text("Existing GitHub content")
        self.post.unlink()
        (self.album / "Lake.jpg").unlink()
        self.run_sync()
        self.assertFalse((self.root / "docs/blog/posts/nextcloud/2026-11-14-first").exists())
        self.assertFalse((self.root / "docs/gallery/albums/Lake").exists())
        self.assertEqual(existing.read_text(), "Existing GitHub content")

    def test_failure_preserves_last_good_snapshot(self):
        self.run_sync()
        marker = self.root / "docs/nextcloud-content.sha256"
        before = marker.read_text()
        with patch.object(self.client, "download", side_effect=RuntimeError("offline")):
            with self.assertRaises(RuntimeError):
                self.run_sync()
        self.assertEqual(marker.read_text(), before)

    def test_concurrent_edit_aborts(self):
        self.run_sync()
        entries = self.client.scan(["博客", "图库"])
        changed = dict(entries)
        name = next(iter(changed))
        changed[name] = Entry(name, "changed", 1, "")
        with patch.object(self.client, "scan", side_effect=[entries, changed]):
            with self.assertRaisesRegex(ValueError, "changed during sync"):
                self.run_sync()

    def test_dry_check_and_expected_digest(self):
        with patch.object(self.client, "download", side_effect=AssertionError("download during check")):
            changed, digest = prepare(self.client, self.config, self.root, check_only=True)
            self.assertTrue(changed)
            self.assertFalse((self.root / "build").exists())
            self.assertEqual(prepare(self.client, self.config, self.root, digest, True, True),
                             (False, digest))
            self.post.write_text("# A new title")
            with self.assertRaisesRegex(ValueError, "since the initial check"):
                prepare(self.client, self.config, self.root, expected_digest=digest)

    def test_incremental_photo_downloads_replacements_moves_and_deletions(self):
        self.config["dav_url"] = "https://cloud.example/public.php/dav/files/published/"
        bay = self.album / "海 湾"
        bay.mkdir()
        photo = bay / "余晖.jpg"
        Image.new("RGB", (90, 70), "red").save(photo)
        def photo_calls():
            with patch.object(self.client, "download", wraps=self.client.download) as download:
                self.run_sync()
            return sorted(args[0].path for args, _ in download.call_args_list
                          if args[0].path.startswith("图库/"))
        gallery = self.root / "docs/gallery/albums/Lake"
        self.assertEqual(photo_calls(), ["图库/Lake/Lake.jpg", "图库/Lake/海 湾/余晖.jpg"])
        first = json.loads((gallery / "quality.json").read_text())
        url = lambda rows, tier: next(r for r in rows if r["name"] == "余晖")["variants"][tier]["src"]
        self.assertIn(quote("海 湾/余晖.jpg"), url(first, "full"))
        self.assertEqual(photo_calls(), [])
        Image.new("RGB", (90, 70), "blue").save(photo)
        self.assertEqual(photo_calls(), ["图库/Lake/海 湾/余晖.jpg"])
        replacement = json.loads((gallery / "quality.json").read_text())
        self.assertNotEqual(url(first, "standard"), url(replacement, "standard"))
        self.assertNotEqual(url(first, "full"), url(replacement, "full"))
        photo.rename(self.album / "renamed.jpg")
        self.assertEqual(photo_calls(), ["图库/Lake/renamed.jpg"])
        self.assertNotIn("余晖", (gallery / "index.md").read_text())
        (self.album / "renamed.jpg").unlink()
        self.assertEqual(photo_calls(), [])
        self.assertEqual(len(json.loads((gallery / "quality.json").read_text())), 1)

    def test_failed_install_restores_all_previous_outputs(self):
        first, second = self.root / "first", self.root / "second"
        first.write_text("original"); second.write_text("old")
        replacement = self.root / "replacement"
        replacement.write_text("new")
        with self.assertRaises(FileNotFoundError):
            replace_snapshot([(replacement, first), (self.root / "missing", second)],
                             self.root / "backup")
        self.assertEqual(first.read_text(), "original")
        self.assertEqual(second.read_text(), "old")

    def test_missing_required_folder_aborts(self):
        self.run_sync()
        self.config["blog_folder"] = "missing"
        with self.assertRaises(ValueError):
            self.run_sync()
        self.assertTrue((self.root / "docs/blog/posts/nextcloud/2026-11-14-first/index.md").exists())

    def test_bad_metadata_aborts(self):
        self.post.write_text("---\ndate: not-a-date\n---\n# Broken")
        with self.assertRaises(ValueError):
            self.run_sync()

    def test_drafts_cannot_be_hidden_by_frontmatter_in_public_share(self):
        self.post.write_text("---\ndraft: true\n---\n# Draft")
        with self.assertRaisesRegex(ValueError, "public Published"):
            self.run_sync()

    def test_slug_collision_aborts(self):
        other = self.cloud / "博客/2026-11-14 first"
        other.mkdir()
        (other / "index.md").write_text("# Another post")
        with self.assertRaisesRegex(ValueError, "same URL slug"):
            self.run_sync()

    def test_symlink_aborts(self):
        (self.post.parent / "outside.md").symlink_to(self.cloud / "草稿/private.md")
        with self.assertRaisesRegex(ValueError, "Symlinks"):
            self.run_sync()

    def test_non_content_files_are_excluded(self):
        (self.post.parent / "private.txt").write_text("NOT_AN_ASSET")
        (self.post.parent / ".hidden.md").write_text("# Hidden")
        self.run_sync()
        self.assertFalse((self.root / "docs/blog/posts/nextcloud/2026-11-14-first/private.txt").exists())

class DavTests(unittest.TestCase):
    def setUp(self):
        self.client = DavSource({"dav_url": "https://cloud.example/public.php/dav/files/token/"})

    def listing(self, paths):
        root = ET.Element(DAV + "multistatus")
        for path, folder, status in paths:
            item = ET.SubElement(root, DAV + "response")
            ET.SubElement(item, DAV + "href").text = path
            ps = ET.SubElement(item, DAV + "propstat")
            ET.SubElement(ps, DAV + "status").text = "HTTP/1.1 " + status
            prop = ET.SubElement(ps, DAV + "prop")
            resource = ET.SubElement(prop, DAV + "resourcetype")
            if folder:
                ET.SubElement(resource, DAV + "collection")
            ET.SubElement(prop, DAV + "creationdate").text = "2026-11-13T05:30:00Z"
            ET.SubElement(prop, DAV + "getetag").text = '"revision"'
            ET.SubElement(prop, DAV + "getcontentlength").text = "10"
        return ET.tostring(root)

    def test_unicode_listing(self):
        base = "/public.php/dav/files/token/" + quote("博客")
        xml = self.listing([(base + "/", True, "200 OK"), (base + "/" + quote("第一篇.md"), False, "200 OK")])
        with patch.object(self.client, "request", return_value=xml):
            entry = self.client.scan(["博客"])["博客/第一篇.md"]
            self.assertEqual(entry.etag, '"revision"')
            self.assertEqual(file_date(entry).isoformat(), "2026-11-13")

    def test_large_video_uses_catalog_metadata_only_in_gallery(self):
        def listing(path, method):
            self.assertEqual(method, "PROPFIND")
            base = self.client.root + quote(path)
            xml = self.listing([(base + "/", True, "200 OK"), (base + "/film.MP4", False, "200 OK")])
            return xml.replace(b">10<", b">25000000000<")
        with patch.object(self.client, "request", side_effect=listing):
            entries = self.client.scan(["blog", "gallery"], gallery_folder="gallery")
        self.assertEqual(list(entries), ["gallery/film.MP4"])
        self.assertEqual(entries["gallery/film.MP4"].size, 25_000_000_000)

    def test_dav_poster_dimensions_and_optional_metadata(self):
        base = self.client.root + "gallery/"
        names = ["vertical.poster.jpg", "landscape.poster.jpg", "unknown.poster.jpg", "film.mp4"]
        root = ET.fromstring(self.listing([(base, True, "200 OK")] +
                                         [(base + n, False, "200 OK") for n in names]))
        for item, pair in zip(root.findall(DAV + "response")[1:], [(540, 960), (960, 540), (0, 0)]):
            prop = item.find(f"{DAV}propstat/{DAV}prop")
            size = ET.SubElement(prop, "{http://nextcloud.org/ns}metadata-photos-size")
            ET.SubElement(size, "width").text = str(pair[0])
            ET.SubElement(size, "height").text = str(pair[1])
        with patch.object(self.client, "request", return_value=ET.tostring(root)) as request:
            entries = self.client.scan(["gallery"], gallery_folder="gallery")
        self.assertEqual([entries["gallery/" + name].dimensions for name in names],
                         [(540, 960), (960, 540), None, None])
        request.assert_called_once_with("gallery", "PROPFIND")

    def test_invalid_responses(self):
        base = "/public.php/dav/files/token/" + quote("博客")
        listings = [[], [(base + "/", True, "403 Forbidden")],
                    [("/other/private.md", False, "200 OK")],
                    [("/public.php/dav/files/token/博客/../private.md", False, "200 OK")],
                    [("https://evil.example/public.php/dav/files/token/博客/x.md", False, "200 OK")]]
        for listing in listings:
            with patch.object(self.client, "request", return_value=self.listing(listing)):
                with self.assertRaises(ValueError):
                    self.client.children("博客")

    def test_download_pins_revision_and_checks_length(self):
        entry = Entry("博客/post.md", '"revision"', 3, "")
        with patch.object(self.client, "request", return_value=b"abc") as call:
            self.assertEqual(self.client.download(entry), b"abc")
            call.assert_called_once_with("博客/post.md", etag='"revision"')
        with patch.object(self.client, "request", return_value=b"wrong-size"):
            with self.assertRaises(ValueError):
                self.client.download(entry)

    def test_unsafe_paths(self):
        for path in ["../draft.md", "/draft.md", "Blog//x", "Blog/./x", "Blog\\x"]:
            with self.assertRaises(ValueError):
                safe_path(path)

if __name__ == "__main__":
    unittest.main()

