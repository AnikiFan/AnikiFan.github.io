"""Restore reviewed albums after Nextcloud sync; full-size JPEGs stay on Nextcloud."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import html
from http.client import HTTPException
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import zipfile

MAX_ARCHIVE = 250 * 1024 * 1024
MAX_EXPANDED = 400 * 1024 * 1024
RANGE_SIZE = 4 * 1024 * 1024


def revision_url(url, album):
    parts = urlsplit(url)
    version = 'v=' + album['archive_sha256'][:16]
    query = f'{parts.query}&{version}' if parts.query else version
    return parts._replace(query=query).geturl()


def download_archive(album, archive):
    size = album['archive_bytes']
    if not 0 < size <= MAX_ARCHIVE:
        raise ValueError('Invalid album archive size')

    def fetch(start):
        end = min(start + RANGE_SIZE, size) - 1
        span = end - start + 1
        request = Request(album['archive_url'], headers={
            'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'})
        for attempt in range(3):
            try:
                with urlopen(request, timeout=90) as response:
                    if response.status == 206:
                        if response.headers.get('Content-Range') != f'bytes {start}-{end}/{size}':
                            raise OSError('Unexpected Content-Range')
                    elif response.status != 200 or span != size:
                        raise OSError(f'Expected a partial response, received HTTP {response.status}')
                    chunk = response.read(span + 1)
                    if len(chunk) != span:
                        raise OSError(f'Received {len(chunk)} of {span} bytes')
                    return chunk
            except (OSError, HTTPException) as error:
                if attempt == 2:
                    raise OSError(f'Failed to download album bytes {start}-{end}') from error

    with ThreadPoolExecutor(max_workers=4) as pool, archive.open('wb') as output:
        for batch in range(0, size, 4 * RANGE_SIZE):
            starts = range(batch, min(size, batch + 4 * RANGE_SIZE), RANGE_SIZE)
            for chunk in pool.map(fetch, starts):
                output.write(chunk)


def install_album(root, album, archive):
    slug = album['slug']
    if not re.fullmatch(r'[a-z0-9-]+', slug):
        raise ValueError('Invalid album slug')
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != album['archive_sha256']:
            raise ValueError('Album archive checksum mismatch')
    metadata = root / 'content/gallery' / slug
    photos = json.loads((metadata / 'quality.json').read_text())
    if len(photos) != album['count']:
        raise ValueError('Album photo count mismatch')
    expected = {photo['variants'][tier]['src']: photo['variants'][tier]['bytes']
                for photo in photos for tier in ('thumb', 'standard', 'hd')}
    for name in expected:
        path = PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or '\\' in name:
            raise ValueError('Unsafe media path')
    for photo in photos:
        url = urlsplit(photo['variants']['full']['src'])
        if url.scheme != 'https' or url.netloc != 'nextcloud.xiaofan.ac.cn' or url.username:
            raise ValueError('Full-resolution images must use the public Nextcloud host')
        for tier in ('standard', 'hd', 'full'):
            download = photo['variants'][tier]['download']
            url = urlsplit(download['src'])
            if (url.scheme != 'https' or url.netloc != 'nextcloud.xiaofan.ac.cn'
                    or url.username or not url.path.lower().endswith('.jpg')
                    or download['bytes'] <= 0):
                raise ValueError('Every quality tier must provide a public JPG download')
    destination = root / 'docs/gallery/albums' / slug
    if destination.exists():
        raise ValueError('Curated album collides with a Nextcloud album')
    with tempfile.TemporaryDirectory(prefix='curated-') as temporary:
        stage = Path(temporary)
        with zipfile.ZipFile(archive) as zipped:
            entries = zipped.infolist()
            if len(entries) != len(expected) or {x.filename for x in entries} != set(expected):
                raise ValueError('Archive contents do not match the album manifest')
            if sum(x.file_size for x in entries) > MAX_EXPANDED:
                raise ValueError('Expanded album exceeds size limit')
            for entry in entries:
                if entry.file_size != expected[entry.filename]:
                    raise ValueError('Media size mismatch')
                target = stage / entry.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                with zipped.open(entry) as source, target.open('wb') as output:
                    shutil.copyfileobj(source, output)
        for photo in photos:
            for variant in photo['variants'].values():
                variant['src'] = revision_url(variant['src'], album)
                if 'download' in variant:
                    download = variant['download']
                    download['src'] = revision_url(download['src'], album)
        (stage / 'quality.json').write_text(json.dumps(photos, ensure_ascii=False, indent=2) + '\n')
        markdown = (metadata / 'index.md').read_text()
        markdown = re.sub(r'(?<=\]\()([^()\s]+\.webp)(?=\))',
                          lambda m: revision_url(m[0], album) if m[0] in expected else m[0],
                          markdown)
        # Keep the page and its photo metadata atomic; the viewer need not wait for another fetch.
        embedded = json.dumps(photos, ensure_ascii=False).replace('<', '\\u003c')
        page = stage / 'index.md'
        page.write_text(markdown + '\n<script type="application/json" id="australia-photo-data">'
                        + embedded + '</script>\n')
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(stage, destination)


def install(root, archive_dir=None):
    albums = json.loads((root / 'config/curated_albums.json').read_text())
    nav_path = root / 'build/nextcloud/nav.json'
    nav = json.loads(nav_path.read_text()) if nav_path.exists() else []
    for album in albums:
        url = urlsplit(album['archive_url'])
        if url.scheme != 'https' or url.netloc != 'nextcloud.xiaofan.ac.cn' or url.username:
            raise ValueError('Album archive must use the public Nextcloud host')
        with tempfile.TemporaryDirectory(prefix='album-download-') as temporary:
            archive = Path(temporary) / 'album.zip'
            if archive_dir:
                shutil.copyfile(archive_dir / PurePosixPath(url.path).name, archive)
            else:
                download_archive(album, archive)
            if archive.stat().st_size != album['archive_bytes']:
                raise ValueError('Incomplete album archive')
            install_album(root, album, archive)
        slug = album['slug']
        title = html.escape(album['title'])
        page = root / 'docs/gallery/index.md'
        intro = page.read_text().replace('New photo collections will appear here.\n', '')
        cover = revision_url(f'albums/{slug}/thumbs/{album["cover"]}', album)
        intro += (f'\n<div class="photo-grid" markdown="1">\n\n<figure markdown="1">\n'
                  f'[![{title}]({cover}){{ loading=lazy }}]'
                  f'(albums/{slug}/index.md)\n<figcaption>{title} · {album["count"]} photos</figcaption>\n'
                  '</figure>\n\n</div>\n')
        page.write_text(intro)
        nav.append({'title': album['title'], 'path': f'gallery/albums/{slug}/index.md'})
        print(f'Installed reviewed album: {album["title"]} ({album["count"]} photos)')
    nav_path.parent.mkdir(parents=True, exist_ok=True)
    nav_path.write_text(json.dumps(nav, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--archive-dir', type=Path, help='Use already downloaded archives for offline verification')
    args = parser.parse_args()
    install(args.root, args.archive_dir)
