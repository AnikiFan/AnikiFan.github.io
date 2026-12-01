import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts.install_curated_albums import download_archive, install, install_album


class CuratedAlbumTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.metadata = self.root / 'content/gallery/australia'
        self.metadata.mkdir(parents=True)
        (self.metadata / 'index.md').write_text('# 澳洲\n[![photo](thumb/test.webp)](standard/test.webp)')
        variants = {tier: {'src': f'{tier}/test.webp', 'bytes': 5}
                    for tier in ('thumb', 'standard', 'hd')}
        variants['full'] = {'src': 'https://nextcloud.xiaofan.ac.cn/public.php/dav/files/test/full.jpg'}
        for tier in ('standard', 'hd', 'full'):
            variants[tier]['download'] = {
                'src': f'https://nextcloud.xiaofan.ac.cn/test/{tier}.jpg', 'bytes': 5}
        (self.metadata / 'quality.json').write_text(json.dumps([{'variants': variants}]))
        self.archive = self.root / 'web.zip'
        with zipfile.ZipFile(self.archive, 'w') as zipped:
            for tier in ('thumb', 'standard', 'hd'):
                zipped.writestr(f'{tier}/test.webp', b'image')
        self.album = {'slug': 'australia', 'title': '澳洲', 'count': 1, 'cover': 'test.webp',
                      'archive_url': 'https://nextcloud.xiaofan.ac.cn/web.zip',
                      'archive_sha256': hashlib.sha256(self.archive.read_bytes()).hexdigest(),
                      'archive_bytes': self.archive.stat().st_size}

    def test_range_download_retries_short_read_and_assembles_in_order(self):
        payload = b'0123456789'
        starts = []

        def serve(request, timeout):
            start, end = map(int, request.get_header('Range')[6:].split('-'))
            starts.append(start)
            data = payload[start:end+1]
            if start == 4 and starts.count(4) == 1:
                data = data[:-1]
            response = BytesIO(data)
            response.status = 206
            response.headers = {'Content-Range': f'bytes {start}-{end}/{len(payload)}'}
            return response

        target = self.root / 'download.zip'
        with patch('scripts.install_curated_albums.RANGE_SIZE', 4), \
             patch('scripts.install_curated_albums.urlopen', side_effect=serve):
            download_archive(dict(self.album, archive_bytes=len(payload)), target)
        self.assertEqual(target.read_bytes(), payload)
        self.assertCountEqual(starts, [0, 4, 4, 8])

    def test_install_merges_gallery_and_preserves_remote_full_resolution(self):
        (self.root / 'config').mkdir()
        (self.root / 'config/curated_albums.json').write_text(json.dumps([self.album]))
        (self.root / 'docs/gallery').mkdir(parents=True)
        (self.root / 'docs/gallery/index.md').write_text('# Gallery\n\nExisting album')
        (self.root / 'build/nextcloud').mkdir(parents=True)
        (self.root / 'build/nextcloud/nav.json').write_text('[{"title":"Existing","path":"existing.md"}]')
        install(self.root, self.root)
        destination = self.root / 'docs/gallery/albums/australia'
        self.assertEqual((destination / 'standard/test.webp').read_bytes(), b'image')
        self.assertFalse((destination / 'full').exists())
        self.assertIn('https://nextcloud', (destination / 'quality.json').read_text())
        page = (destination / 'index.md').read_text()
        self.assertIn('id="australia-photo-data"', page)
        embedded = page.split('id="australia-photo-data">', 1)[1].split('</script>', 1)[0]
        self.assertEqual(json.loads(embedded), json.loads((destination / 'quality.json').read_text()))
        suffix = '?v=' + self.album['archive_sha256'][:16]
        self.assertIn(f'[![photo](thumb/test.webp{suffix})](standard/test.webp{suffix})', page)
        published = json.loads(embedded)[0]['variants']
        self.assertEqual(published['hd']['src'], 'hd/test.webp' + suffix)
        self.assertEqual(published['full']['download']['src'], 'https://nextcloud.xiaofan.ac.cn/test/full.jpg' + suffix)
        self.assertIn('thumbs/test.webp' + suffix, (self.root / 'docs/gallery/index.md').read_text())
        self.assertIn('Existing album', (self.root / 'docs/gallery/index.md').read_text())
        self.assertEqual(len(json.loads((self.root / 'build/nextcloud/nav.json').read_text())), 2)

    def test_corrupt_download_never_installs(self):
        with self.archive.open('ab') as output:
            output.write(b'corruption')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            install_album(self.root, self.album, self.archive)
        self.assertFalse((self.root / 'docs/gallery/albums/australia').exists())

    def test_archive_cannot_add_unreviewed_files(self):
        with zipfile.ZipFile(self.archive, 'a') as zipped:
            zipped.writestr('../unexpected', b'bad')
        self.album['archive_sha256'] = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'contents'):
            install_album(self.root, self.album, self.archive)
        self.assertFalse((self.root / 'docs/gallery/albums/australia').exists())

    def test_name_collision_preserves_other_album(self):
        destination = self.root / 'docs/gallery/albums/australia'
        destination.mkdir(parents=True)
        (destination / 'existing.jpg').write_bytes(b'keep')
        with self.assertRaisesRegex(ValueError, 'collides'):
            install_album(self.root, self.album, self.archive)
        self.assertEqual((destination / 'existing.jpg').read_bytes(), b'keep')

    def test_webp_download_is_rejected(self):
        path = self.metadata / 'quality.json'
        photos = json.loads(path.read_text())
        photos[0]['variants']['standard']['download']['src'] = 'https://nextcloud.xiaofan.ac.cn/test.webp'
        path.write_text(json.dumps(photos))
        with self.assertRaisesRegex(ValueError, 'JPG download'):
            install_album(self.root, self.album, self.archive)
