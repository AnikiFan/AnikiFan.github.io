import json
from pathlib import Path
import re
import tempfile
import unittest
from urllib.parse import unquote, urlsplit

from PIL import Image

from scripts.folder_gallery import make_folder_gallery


class FolderGalleryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.mirror = self.root / "source"
        self.album = self.mirror / "图库/2026-australia"
        self.album.mkdir(parents=True)
        self.folder = "图库"
        self.dav = "https://cloud.example/public.php/dav/files/share/"
        self.run_number = 0

    def photo(self, path, color="red"):
        p = self.album / path
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (210, 125), color).save(p)
        return p

    def render(self, **kwargs):
        self.run_number += 1
        self.out = self.root / f"result-{self.run_number}"
        self.cards = make_folder_gallery(self.mirror, self.out, self.folder, dav_url=self.dav,
                                        cache_dir=self.root / "cache", **kwargs)
        self.result = self.out / "2026-australia"
        return json.loads((self.result / "quality.json").read_text())

    def test_folders_highlights_optional_note_and_media_links(self):
        self.photo("五星精选/2026-11-23/DSC00497.jpg")
        self.photo("2026-11-21/photo.jpg")
        self.photo("海边 #1/岩石 & 浪/photo.jpg")
        self.photo('海边 #1/岩石 & 浪/a<hi>#.png')
        self.photo("cover.jpg")
        self.photo(".hidden/private.jpg")
        (self.album / "index.md").write_text(
            '---\ntitle: "A & B"\ndefault_rating: 4\ncover: 五星精选/2026-11-23/DSC00497.jpg\n---\n\nSummer notes.')
        rows = self.render()
        self.assertEqual(len(rows), 5)
        self.assertEqual(len({p["slug"] for p in rows}), 5)
        page = (self.result / "index.md").read_text()
        self.assertIn('data-album-title="A &amp; B"', page)
        self.assertIn('href="#highlights"', page)
        self.assertIn('href="#day-2026-11-21"', page)
        self.assertIn("海边 #1 / 岩石 &amp; 浪", page)
        self.assertIn("a&lt;hi&gt;#", page)
        highlight = rows[0]
        self.assertEqual((highlight["name"], highlight["rating"], highlight["date"]),
                         ("DSC00497", 5, "2026-11-23"))
        self.assertEqual(self.cards[0]["cover"], Path(highlight["variants"]["thumb"]["src"]).name)
        png = next(row for row in rows if row["name"].startswith("a<"))
        self.assertEqual(png["rating"], 4)
        full = png["variants"]["full"]
        self.assertEqual(full["download"]["extension"], "png")
        self.assertIn("/图库/2026-australia/海边 #1/岩石 & 浪/a<hi>#.png", unquote(urlsplit(full["src"]).path))
        self.assertTrue(urlsplit(full["src"]).query.startswith("v="))
        for tier in ("standard", "hd"):
            variant = png["variants"][tier]
            with Image.open(self.result / variant["src"]) as im:
                self.assertEqual(im.format, "WEBP")
            with Image.open(self.result / variant["download"]["src"]) as im:
                self.assertEqual(im.format, "JPEG")

    def test_one_grid_uses_a_shared_order_for_photos_and_videos(self):
        day = "2026-11-23"
        self.photo(f"{day}/01-beach.jpg")
        self.photo(f"{day}/03-coast.jpg")
        (self.album / day / "02-waves.MP4").touch()
        self.photo("五星精选/sunset.jpg")

        def order_in_day():
            rows = self.render()
            page = (self.result / "index.md").read_text()
            group = page.split('class="australia-grid australia-grid-mixed">', 1)[1].split("</div>", 1)[0]
            self.assertNotIn('class="australia-videos"', page)
            self.assertEqual(group.count("<figure"), 3)
            self.assertEqual(group.count("--media-ratio:"), 2)
            return re.findall(r"<figcaption>([^<]+)</figcaption>", group), [r["name"] for r in rows]

        self.assertEqual(order_in_day()[0], ["01-beach", "02-waves", "03-coast"])
        (self.album / "index.md").write_text(
            f"---\nmedia_order:\n  - {day}/withdrawn.jpg\n  - {day}/03-coast.jpg\n"
            f"  - {day}/02-waves.MP4\n---\n")
        sequence, photos = order_in_day()
        self.assertEqual(sequence, ["03-coast", "02-waves", "01-beach"])
        self.assertEqual(photos, ["sunset", "03-coast", "01-beach"])

    def test_album_urls_are_independent_of_other_folder_names(self):
        self.photo("base.jpg")
        gallery = self.mirror / self.folder
        base_photo = self.album / "base.jpg"

        def add(name):
            directory = gallery / name
            directory.mkdir()
            (directory / "image.jpg").write_bytes(base_photo.read_bytes())

        add("A-B")
        self.render()
        first = {c["title"]: c["slug"] for c in self.cards}
        for name in ["A B", "A~20B", "a-b", "photos", "~album-photos", "夏至 海边", "+" * 200]:
            add(name)
        (gallery / "loose.jpg").write_bytes(base_photo.read_bytes())
        self.render()
        cards = {c["title"]: c["slug"] for c in self.cards if c["slug"] != "photos"}
        self.assertEqual(first["A-B"], cards["A-B"])
        self.assertEqual(cards["2026-australia"], "2026-australia")
        self.assertEqual(len(set(c["slug"] for c in self.cards)), len(self.cards))
        for c in self.cards:
            page = self.out / c["slug"] / "index.md"
            self.assertTrue(page.is_file())
        self.assertIn("loose", (self.out / "photos" / "index.md").read_text())
        self.assertNotEqual(cards["photos"], "photos")
        self.assertNotEqual(cards["A B"], cards["a-b"])
        (gallery / "A-B" / "image.jpg").unlink()
        self.render()
        self.assertEqual(cards["A B"], next(c["slug"] for c in self.cards if c["title"] == "A B"))

    def test_reuse_replace_move_and_remove(self):
        file = self.photo("a.jpg")
        key = file.relative_to(self.mirror).as_posix()
        requests = []

        def build(rev):
            return self.render(revisions={key: rev}, ensure_source=requests.append)[0]

        first = build("etag1")
        self.assertEqual(requests, [file])
        requests.clear()
        file.write_bytes(b"")  # an undownloaded remote placeholder
        self.assertEqual(build("etag1"), first)
        self.assertEqual(requests, [])
        self.photo("a.jpg", "blue")
        changed = build("etag2")
        self.assertEqual(requests, [file])
        self.assertEqual(changed["slug"], first["slug"])
        self.assertNotEqual(changed["variants"]["standard"]["src"], first["variants"]["standard"]["src"])
        self.assertEqual(len(list((self.root / "cache").iterdir())), 1)
        moved = self.album / "新分类/a.jpg"
        moved.parent.mkdir()
        file.rename(moved)
        self.photo("more.jpg")
        keys = self.render()
        self.assertEqual(len(keys), 2)
        self.assertIn("新分类", (self.result / "index.md").read_text())
        moved.unlink()
        self.assertEqual(len(self.render()), 1)
        self.assertNotIn("新分类", (self.result / "index.md").read_text())
