/* Album previews use separate silent clips. Full-length videos load on opening the viewer. */
(() => {
  let dispose = () => {};

  function setup() {
    dispose();
    const album = document.querySelector('.australia-album');
    const links = [...(album?.querySelectorAll('a.australia-video-open') || [])];
    if (!links.length) return;
    if (typeof HTMLDialogElement === 'undefined' || !HTMLDialogElement.prototype.showModal) {
      for (const link of links) {
        const video = document.createElement('video');
        video.controls = true;
        video.playsInline = true;
        video.preload = 'none';
        video.src = link.href;
        const poster = link.querySelector('video')?.poster;
        if (poster) video.poster = poster;
        link.replaceWith(video);
      }
      return;
    }

    const page = new AbortController();
    const on = (element, type, handler, options = {}) =>
      element.addEventListener(type, handler, { ...options, signal: page.signal });
    const cards = links.map(link => {
      let sources;
      try { sources = JSON.parse(link.dataset.videoSources); } catch { /* Use the link on older pages. */ }
      if (!Array.isArray(sources) || !sources.length) sources = [{ label: '原画', src: link.href }];
      const figure = link.closest('figure');
      const preview = link.querySelector('video');
      if (preview) {
        if (preview.poster && !figure.style.getPropertyValue('--media-ratio')) {
          const poster = new Image();
          on(poster, 'load', () => {
            if (!figure.style.getPropertyValue('--media-ratio') && poster.naturalHeight) {
              figure.style.setProperty('--media-ratio', String(poster.naturalWidth / poster.naturalHeight));
            }
          }, { once: true });
          poster.src = preview.poster;
        }
        on(preview, 'loadedmetadata', () => {
          if (preview.videoHeight) figure.style.setProperty('--media-ratio', String(preview.videoWidth / preview.videoHeight));
        });
      }
      return { link, sources, figure, preview, visibility: 0, unavailable: false };
    });

    const dialog = document.createElement('dialog');
    dialog.className = 'australia-viewer gallery-video-viewer';
    dialog.setAttribute('aria-labelledby', 'gallery-video-title');
    dialog.innerHTML = `
      <header class="australia-viewer-header">
        <div class="australia-viewer-heading"><span class="australia-viewer-eyebrow"></span><h2 id="gallery-video-title"></h2></div>
        <button type="button" class="australia-icon-button australia-close" aria-label="关闭视频" title="关闭 · Esc" autofocus>×</button>
      </header>
      <div class="gallery-video-stage"><video controls playsinline preload="none" aria-labelledby="gallery-video-title"></video></div>
      <div class="australia-viewer-meta">
        <span class="australia-viewer-status" role="status"></span>
        <a class="gallery-video-direct" hidden>直接打开视频</a>
      </div>
      <footer class="australia-viewer-footer">
        <nav class="australia-viewer-navigation" aria-label="切换视频">
          <button type="button" class="australia-icon-button australia-previous" aria-label="上一段视频" title="上一段">‹</button>
          <span class="australia-viewer-counter"></span>
          <button type="button" class="australia-icon-button australia-next" aria-label="下一段视频" title="下一段">›</button>
        </nav>
        <div class="australia-quality" role="group" aria-label="视频分辨率"></div>
      </footer>`;
    document.body.append(dialog);
    const find = selector => dialog.querySelector(selector);
    const player = find('video');
    const quality = find('.australia-quality');
    const status = find('.australia-viewer-status');
    const direct = find('.gallery-video-direct');
    const previous = find('.australia-previous');
    const next = find('.australia-next');
    find('.australia-viewer-eyebrow').textContent = album.dataset.albumTitle || '相册';
    let index = 0;
    let preferredLabel = '720p';
    let selected;
    let stream;
    let restoring;

    function loadSource(source, state) {
      stream?.abort();
      stream = new AbortController();
      const options = { signal: stream.signal };
      selected = source;
      restoring = state;
      const url = new URL(source.src, document.baseURI).href;
      const buttons = [...quality.querySelectorAll('button')];
      for (const button of buttons) button.setAttribute('aria-pressed', String(button.dataset.label === source.label));
      direct.href = url;
      direct.hidden = true;
      status.textContent = '正在加载视频…';
      player.addEventListener('error', () => {
        if (player.currentSrc !== url) return;
        status.textContent = '视频加载失败，请切换分辨率或直接打开视频。';
        direct.hidden = false;
      }, options);
      player.addEventListener('loadedmetadata', () => {
        if (player.currentSrc !== url) return;
        const { videoWidth: w, videoHeight: h } = player;
        if (w && h) {
          const ratio = String(w / h);
          player.style.setProperty('--media-ratio', ratio);
          cards[index].figure.style.setProperty('--media-ratio', ratio);
        }
        status.textContent = w && h ? `${w} × ${h}` : '';
        if (source.label === '原画' && w && h) {
          buttons.find(b => b.dataset.label === source.label).textContent = `${Math.min(w, h)}p · 原画`;
        }
        player.playbackRate = state.rate;
        if (state.time > 0 && Number.isFinite(player.duration)) {
          player.currentTime = Math.min(state.time, player.duration);
        }
        restoring = null;
      }, options);
      player.src = url;
      player.load();
      if (state.play) player.play().catch(() => { /* Native controls allow a manual start. */ });
    }

    function openClip(position) {
      index = position;
      const { link, sources, figure, preview } = cards[index];
      player.style.setProperty('--media-ratio', figure.style.getPropertyValue('--media-ratio'));
      find('#gallery-video-title').textContent = link.dataset.videoTitle;
      find('.australia-viewer-counter').textContent = `${String(index + 1).padStart(2, '0')} / ${cards.length}`;
      previous.disabled = index === 0;
      next.disabled = index === cards.length - 1;
      if (preview?.poster) player.poster = preview.poster;
      else player.removeAttribute('poster');
      const rate = player.playbackRate;
      quality.replaceChildren(...sources.map(source => {
        const button = document.createElement('button');
        button.type = 'button';
        button.dataset.label = source.label;
        button.textContent = source.label;
        return button;
      }));
      loadSource(sources.find(s => s.label === preferredLabel) || sources[0], { play: true, time: 0, rate });
    }
    on(quality, 'click', event => {
      const button = event.target.closest('button');
      if (!button || button.dataset.label === selected.label) return;
      const source = cards[index].sources.find(s => s.label === button.dataset.label);
      preferredLabel = source.label;
      loadSource(source, restoring || { play: !player.paused && !player.ended, time: player.currentTime, rate: player.playbackRate });
    });
    on(previous, 'click', () => openClip(index - 1));
    on(next, 'click', () => openClip(index + 1));
    on(find('.australia-close'), 'click', () => dialog.close());
    on(dialog, 'keydown', event => {
      // Arrow keys on the native player seek or adjust volume.
      if (event.target === player || event.altKey || event.metaKey || event.ctrlKey) return;
      if (event.key === 'ArrowLeft' && !previous.disabled) { event.preventDefault(); openClip(index - 1); }
      if (event.key === 'ArrowRight' && !next.disabled) { event.preventDefault(); openClip(index + 1); }
    });

    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const connection = navigator.connection;
    const previews = cards.filter(c => c.preview && c.link.dataset.videoPreview);
    const active = new Set();
    let observer;
    function release(media) {
      media.pause();
      media.removeAttribute('src');
      media.load();
    }
    function updatePreviews() {
      const unobstructed = !document.hidden && !document.querySelector('dialog[open]');
      const autoplay = unobstructed && !motion.matches && !connection?.saveData;
      const visible = autoplay ? previews.filter(c => c.visibility > 0 && !c.unavailable) : [];
      visible.sort((a, b) => b.visibility - a.visibility);
      const desired = visible.slice(0, 2);
      for (const card of active) {
        if (desired.includes(card)) continue;
        active.delete(card);
        release(card.preview);
      }
      for (const card of desired) {
        if (active.has(card)) continue;
        active.add(card);
        const video = card.preview;
        video.muted = true;
        video.src = card.link.dataset.videoPreview;
        video.play().catch(error => {
          if (error.name === 'AbortError' || !active.has(card) || page.signal.aborted) return;
          card.unavailable = true;
          updatePreviews();
        });
      }
    }
    if ('IntersectionObserver' in window) {
      const byLink = new Map(previews.map(c => [c.link, c]));
      observer = new IntersectionObserver(entries => {
        for (const e of entries) byLink.get(e.target).visibility = e.isIntersecting ? e.intersectionRatio : 0;
        updatePreviews();
      }, { threshold: [0, 0.1, 0.4, 0.7, 1] });
    }
    for (const card of previews) observer?.observe(card.link);
    on(document, 'visibilitychange', updatePreviews);
    on(document, 'toggle', updatePreviews, { capture: true });
    on(motion, 'change', updatePreviews);
    if (connection) on(connection, 'change', updatePreviews);
    updatePreviews();

    cards.forEach(({ link }, position) => on(link, 'click', event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      dialog.showModal();
      updatePreviews();
      openClip(position);
    }));
    on(dialog, 'close', () => {
      if (dialog.open) return;
      stream?.abort();
      release(player);
      updatePreviews();
    });
    dispose = () => {
      page.abort();
      observer?.disconnect();
      stream?.abort();
      release(player);
      for (const card of active) release(card.preview);
      active.clear();
      dialog.remove();
    };
  }
  if (typeof document$ !== 'undefined') document$.subscribe(setup);
  else if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup, { once: true });
  else setup();
})();
