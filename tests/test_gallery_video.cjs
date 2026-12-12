// Run the native media controls and automatic previews in an installed headless Chrome.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { spawn, spawnSync } = require('node:child_process');
const { once } = require('node:events');

async function exerciseViewer() {
  const check = (ok, message) => { if (!ok) throw Error(message); };
  async function until(predicate, description) {
    for (let i = 0; i < 150; i++) {
      if (predicate()) return;
      await new Promise(r => setTimeout(r, 50));
    }
    throw Error(description);
  }
  const links = [...document.querySelectorAll('.australia-video-open')];
  const previews = links.map(link => link.querySelector('video'));
  const dialog = document.querySelector('dialog');
  const player = dialog.querySelector('video');
  const ratio = el => {
    const bounds = el.getBoundingClientRect();
    return bounds.width / bounds.height;
  };
  const portrait = el => Math.abs(ratio(el) - 9 / 16) < 0.01;
  await until(() => portrait(previews[4]) && portrait(previews[5]), 'portrait card sizing with embedded dimensions or only a poster');
  const tier = label => dialog.querySelector('[data-label="' + label + '"]');
  await until(() => previews.filter(v => v.currentTime > 0 && !v.paused).length === 2, 'visible previews did not play');
  check(previews.filter(v => v.hasAttribute('src')).length === 2, 'offscreen previews loaded');
  check(previews.every(v => v.muted && v.loop && v.playsInline), 'preview properties');
  const before = await (await fetch('/requests')).json();
  check(before.every(url => url.startsWith('/preview')), 'full video fetched before opening');
  check(links.every(link => !link.closest('figure').querySelector('button')), 'unexpected preview control on a card');
  check(['::before', '::after'].every(pseudo => getComputedStyle(links[0], pseudo).content === 'none'), 'unexpected overlay icon on a card');
  links[0].click();
  await until(() => player.videoHeight === 720 && player.currentTime > 0.1, 'default playback');
  check(previews.every(v => v.paused), 'previews continued behind dialog');
  player.pause();
  player.volume = 0.4;
  player.muted = true;
  player.playbackRate = 1.25;
  player.currentTime = 1.2;
  await until(() => !player.seeking, 'initial seek');
  tier('480p').click();
  await until(() => player.videoHeight === 480 && !player.seeking && player.currentTime > 1, 'paused quality change');
  check(player.paused && Math.abs(player.currentTime - 1.2) < 0.08, 'paused position lost');
  check(player.volume === 0.4 && player.muted && player.playbackRate === 1.25, 'audio or speed lost');
  tier('原画').click();
  tier('720p').click();
  await until(() => player.videoHeight === 720 && !player.seeking && player.currentTime > 1, 'rapid quality changes');
  await player.play();
  tier('原画').click();
  await until(() => player.videoHeight === 1080 && player.currentTime > 1.4 && !player.paused, 'playing quality change');
  check(tier('原画').textContent.includes('1080p'), 'actual original resolution');
  dialog.querySelector('.australia-next').click();
  await until(() => dialog.querySelector('h2').textContent === 'Clip 2' && player.videoHeight === 160, 'next clip');
  check(portrait(player) && player.controls, 'portrait native player was forced into a landscape frame');
  check(portrait(previews[1]), 'portrait dimensions lost when preview unloaded');
  dialog.querySelector('.australia-close').click();
  await until(() => !dialog.open && !player.hasAttribute('src'), 'close did not release stream');
  await until(() => previews.some(v => v.currentTime > 0 && !v.paused), 'previews did not resume');
  window.scrollTo(0, document.documentElement.scrollHeight);
  await until(() => previews.slice(0, 3).every(v => !v.hasAttribute('src')), 'offscreen previews still playing');
  window.galleryTestMotion.matches = true;
  window.galleryTestMotion.dispatchEvent(new Event('change'));
  await until(() => previews.every(v => !v.hasAttribute('src')), 'reduced motion ignored');
  links.at(-1).click();
  await until(() => dialog.open && player.currentTime > 0.1, 'open a complete video with reduced motion');
}

test('video preview scheduling and native quality switching', { timeout: 60000 }, async t => {
  const chrome = [process.env.CHROME_BIN, 'google-chrome', 'chromium', 'chromium-browser']
    .find(cmd => cmd && spawnSync(cmd, ['--version'], { stdio: 'ignore' }).status === 0);
  if (!chrome || spawnSync('ffmpeg', ['-version'], { stdio: 'ignore' }).status !== 0) {
    return t.skip('Chrome and FFmpeg are needed for this browser test');
  }
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'gallery-video-'));
  const script = fs.readFileSync(path.join(__dirname, '../docs/javascripts/gallery-video.js'));
  let browser;
  const requests = [];
  let finish;
  const result = new Promise(resolve => { finish = resolve; });
  const css = fs.readFileSync(path.join(__dirname, '../docs/stylesheets/australia.css'), 'utf8');
  const poster = 'data:image/svg+xml,%3Csvg%20xmlns=%22http://www.w3.org/2000/svg%22%20width=%2290%22%20height=%22160%22/%3E';
  const cards = Array.from({ length: 6 }, (_, index) => {
    const sources = [['原画', '1080'], ['720p', '720'], ['480p', '480']].map(([label, file]) =>
      ({ label, src: '/' + (index === 1 ? 'portrait' : file) + '.mp4?clip=' + index }));
    return `<figure class="australia-video" ${index === 4 ? 'style="--media-ratio:.5625"' : ''}><a href="${sources[0].src}" class="australia-video-open" data-video-title="Clip ${index + 1}"
      data-video-sources='${JSON.stringify(sources)}' data-video-preview="/${index === 1 ? 'preview-portrait' : 'preview'}.mp4?clip=${index}">
      <video muted playsinline loop preload="none" ${index === 5 ? 'poster="' + poster + '"' : ''}></video></a><figcaption>Clip ${index + 1}</figcaption></figure>`;
  });
  const fixture = `<!doctype html><meta charset="utf-8"><style>${css}
    .australia-album {display:grid;grid-template-columns:repeat(3,1fr)} figure {margin:6px}
    .gap {grid-column:span 3;height:120vh} .australia-video-open {display:block} video {width:100%}
    </style><main class="australia-album">${cards.slice(0,3).join('')}<div class="gap"></div>${cards.slice(3).join('')}</main>
    <script>window.galleryTestMotion=Object.assign(new EventTarget(),{matches:false});window.matchMedia=()=>window.galleryTestMotion</script>
    <script src="/viewer.js"></script><script>
    window.addEventListener('load', async () => { let error='';
      try {await (${exerciseViewer.toString()})();} catch (e) {error=String(e.stack||e);}
      await fetch('/result',{method:'POST',body:error}); });
    </script>`;
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url, 'http://localhost').pathname;
    if (pathname === '/result') {
      let body = ''; req.on('data', chunk => { body += chunk; });
      req.on('end', () => { res.end(); finish(body); });
    } else if (pathname === '/requests') res.end(JSON.stringify(requests));
    else if (pathname === '/viewer.js') { res.setHeader('Content-Type','text/javascript'); res.end(script); }
    else if (pathname === '/') { res.setHeader('Content-Type', 'text/html; charset=utf-8'); res.end(fixture); }
    else if (/^\/(1080|720|480|preview|preview-portrait|portrait)\.mp4$/.test(pathname)) {
      requests.push(req.url);
      const data = fs.readFileSync(path.join(tmp, pathname.slice(1)));
      const range = /^bytes=(\d+)-(\d*)$/.exec(req.headers.range || '');
      const start = range ? Number(range[1]) : 0;
      const end = range?.[2] ? Math.min(Number(range[2]), data.length - 1) : data.length - 1;
      res.setHeader('Content-Type','video/mp4'); res.setHeader('Accept-Ranges','bytes');
      if (range) { res.statusCode = 206; res.setHeader('Content-Range', `bytes ${start}-${end}/${data.length}`); }
      res.end(data.subarray(start, end+1));
    } else { res.statusCode = 404; res.end(); }
  });
  let timer;
  try {
    for (const [name, size] of [['1080','1920x1080'], ['720','1280x720'], ['480','854x480'], ['preview','160x90'], ['preview-portrait','90x160'], ['portrait','90x160']]) {
      const ff = spawnSync('ffmpeg', ['-v','error','-f','lavfi','-i','color=c=blue:s='+size+':r=12',
        '-t','5','-c:v','libx264','-threads','2','-preset','ultrafast','-movflags','+faststart',path.join(tmp,name+'.mp4')]);
      assert.equal(ff.status, 0, ff.stderr?.toString());
    }
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    browser = spawn(chrome, ['--headless','--no-sandbox','--disable-gpu','--no-proxy-server',
      '--autoplay-policy=no-user-gesture-required','--window-size=1000,750','--user-data-dir='+path.join(tmp,'profile'),
      'http://127.0.0.1:'+server.address().port], { stdio:'ignore' });
    timer = setTimeout(() => finish('Browser test timed out'), 45000);
    assert.equal(await result, '');
  } finally {
    clearTimeout(timer);
    if (browser && browser.exitCode === null && !browser.signalCode) {
      const done = once(browser, 'exit'); browser.kill(); await done;
    }
    server.closeAllConnections(); server.close();
    fs.rmSync(tmp, {recursive:true, force:true, maxRetries:5, retryDelay:100});
  }
});
