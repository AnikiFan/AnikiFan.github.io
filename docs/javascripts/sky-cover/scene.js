(() => {
  'use strict';

  const radians = degrees => degrees * Math.PI / 180;
  const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));
  const instances = new Map();
  const skyVertex = `
    attribute vec2 aPoint;
    varying vec2 vScreen;
    void main() {
      vScreen = aPoint;
      gl_Position = vec4(aPoint, 0.0, 1.0);
    }`;
  const skyProjection = `
    vec2 skyUV(vec3 direction, float seconds) {
      vec3 ray = normalize(direction);
      vec2 angles = vec2(atan(ray.x, -ray.z), asin(ray.y));
      vec2 uv = vec2(0.5) + angles / vec2(2.02458, 1.20428);
      // Two very slow layers of wind advect different parts of the cloud bank.
      float b = smoothstep(0.2, 0.8, uv.y + 0.14 * sin(uv.x * 5.1));
      uv.x += mix(0.008 * sin(seconds * 0.027), 0.015 * sin(seconds * 0.022), b);
      uv.y += 0.004 * (sin(seconds * 0.022 + uv.x * 5.0) - sin(uv.x * 5.0));
      return uv;
    }`;
  const skyFragment = `
    precision highp float;
    varying vec2 vScreen;
    uniform sampler2D uSky;
    uniform vec3 uRight, uUp, uForward;
    uniform vec2 uHalf;
    uniform float uTime;
    ${skyProjection}
    void main() {
      vec3 direction = uForward + uRight * (vScreen.x * uHalf.x) + uUp * (vScreen.y * uHalf.y);
      gl_FragColor = vec4(texture2D(uSky, skyUV(direction, uTime)).rgb, 1.0);
    }`;

  function link(gl, vertexSource, fragmentSource) {
    const program = gl.createProgram();
    const shaders = [];
    try {
      for (const [type, source] of [[gl.VERTEX_SHADER, vertexSource], [gl.FRAGMENT_SHADER, fragmentSource]]) {
        const shader = gl.createShader(type);
        shaders.push(shader);
        gl.shaderSource(shader, source);
        gl.compileShader(shader);
        if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
        gl.attachShader(program, shader);
      }
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
      return program;
    } catch (error) {
      gl.deleteProgram(program);
      throw error;
    } finally {
      shaders.forEach(shader => gl.deleteShader(shader));
    }
  }

  function createRenderer(hero, canvas) {
    const gl = canvas.getContext('webgl', {
      alpha: false, antialias: false, depth: false, stencil: false,
      premultipliedAlpha: false, powerPreference: 'low-power'
    });
    if (!gl) throw Error('WebGL is unavailable');

    const base = (hero.dataset.skyAssets || 'assets/').replace(/\/?$/, '/');
    const textures = new Map();
    const loadingImages = new Map();
    function asset(name) {
      if (window.SkyAssetMap?.[name]) return window.SkyAssetMap[name];
      const url = new URL(base + name, document.baseURI);
      if (hero.dataset.skyVersion) url.searchParams.set('v', hero.dataset.skyVersion);
      return url.href;
    }
    function image(name) {
      if (!loadingImages.has(name)) {
        const pending = new Promise((resolve, reject) => {
          const img = new Image();
          img.crossOrigin = 'anonymous';
          img.onload = () => resolve(img);
          img.onerror = () => reject(Error('Unable to load sky-cover asset: ' + name));
          img.src = asset(name);
        });
        loadingImages.set(name, pending);
      }
      return loadingImages.get(name);
    }
    function texture(name) {
      if (!textures.has(name)) {
        const pending = image(name).then(img => {
          const tex = gl.createTexture();
          gl.bindTexture(gl.TEXTURE_2D, tex);
          gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
          gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
          // Arbitrary sized photos and cutouts must remain WebGL1-complete.
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
          return tex;
        }).finally(() => loadingImages.delete(name));
        textures.set(name, pending);
      }
      return textures.get(name);
    }
    return { gl, asset, image, texture, skyProjection, program: (vs, fs) => link(gl, vs, fs) };
  }

  async function skyPass(scene) {
    const { gl } = scene;
    const sky = await scene.texture('sky.webp');
    const program = scene.program(skyVertex, skyFragment);
    const point = gl.getAttribLocation(program, 'aPoint');
    const uniform = key => gl.getUniformLocation(program, key);
    const skyMap = uniform('uSky'), right = uniform('uRight'), up = uniform('uUp');
    const forward = uniform('uForward'), half = uniform('uHalf'), time = uniform('uTime');
    const triangle = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, triangle);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 3,-1, -1,3]), gl.STATIC_DRAW);
    return (seconds, camera) => {
      gl.useProgram(program);
      gl.bindBuffer(gl.ARRAY_BUFFER, triangle);
      gl.enableVertexAttribArray(point);
      gl.vertexAttribPointer(point, 2, gl.FLOAT, false, 0, 0);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, sky);
      gl.uniform1i(skyMap, 0);
      gl.uniform3fv(right, camera.right);
      gl.uniform3fv(up, camera.up);
      gl.uniform3fv(forward, camera.forward);
      gl.uniform2f(half, camera.halfX, camera.halfY);
      gl.uniform1f(time, seconds);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      gl.disableVertexAttribArray(point);
    };
  }

  function updateCamera(camera, yaw, pitch) {
    const sy = Math.sin(yaw), cy = Math.cos(yaw), sp = Math.sin(pitch), cp = Math.cos(pitch);
    const { right, up, forward, position, vp, halfX, halfY } = camera;
    right.set([cy, 0, sy]);
    up.set([-sy * sp, cp, cy * sp]);
    forward.set([sy * cp, sp, -cy * cp]);
    // A reclining viewer turns about their neck. Nearby stalks move relative to the sky.
    position.set([0.13 * sy, 0.09 * sp, 0.11 * (1 - cy * cp)]);
    const near = 0.035, far = 20000;
    const a = (far + near) / (far - near), b = -2 * far * near / (far - near);
    let eyeX = 0, eyeY = 0, eyeZ = 0;
    for (let i = 0; i < 3; i++) {
      vp[i * 4] = right[i] / halfX;
      vp[i * 4 + 1] = up[i] / halfY;
      vp[i * 4 + 2] = a * forward[i];
      vp[i * 4 + 3] = forward[i];
      eyeX += right[i] * position[i];
      eyeY += up[i] * position[i];
      eyeZ += forward[i] * position[i];
    }
    vp[12] = -eyeX / halfX;
    vp[13] = -eyeY / halfY;
    vp[14] = b - a * eyeZ;
    vp[15] = -eyeZ;
  }

  function mount(hero) {
    const canvas = hero.querySelector('canvas');
    if (!canvas) return;
    const life = new AbortController();
    const { signal } = life;
    const on = (target, event, fn, opts = {}) => target.addEventListener(event, fn, { ...opts, signal });
    const camera = {
      vp: new Float32Array(16), position: new Float32Array(3), right: new Float32Array(3),
      up: new Float32Array(3), forward: new Float32Array(3), width: 1, height: 1, halfX: .637, halfY: .358
    };
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    let paused = media.matches, inView = true, raf = 0, last = 0, elapsed = 0;
    let yaw = 0, pitch = 0, goalYaw = 0, goalPitch = 0, limitY = radians(10);
    let frameDirty = true, pointer = null, drawPasses = null, renderer = null, resizeObserver, intersection;
    let generation = 0;
    const limitX = radians(20);
    const matching = selector => Array.from(document.querySelectorAll(selector)).filter(control =>
      hero.contains(control) || (hero.id && control.getAttribute('aria-controls') === hero.id));
    const pauseButtons = matching('[data-sky-pause]');
    const flybyButtons = matching('[data-sky-flight]');

    // All layers use straight-alpha compositing. Reset shared state at pass boundaries.
    function draw(seconds) {
      const gl = renderer.gl;
      gl.viewport(0, 0, camera.width, camera.height);
      gl.disable(gl.DEPTH_TEST);
      gl.depthMask(false);
      gl.disable(gl.CULL_FACE);
      gl.disable(gl.SCISSOR_TEST);
      gl.disable(gl.BLEND);
      drawPasses[0](seconds, camera);
      gl.enable(gl.BLEND);
      gl.blendEquation(gl.FUNC_ADD);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      drawPasses[1](seconds, camera);
      drawPasses[2](seconds, camera);
    }
    function request() {
      if (!raf && drawPasses && inView && !document.hidden && !signal.aborted) raf = requestAnimationFrame(tick);
    }
    function tick(now) {
      raf = 0;
      if (document.hidden || !inView || !drawPasses || signal.aborted) return;
      const moving = Math.abs(yaw - goalYaw) + Math.abs(pitch - goalPitch) > 0.00004;
      // Cap idle sky animation at 30 fps. Dragging uses the display refresh rate.
      if (last && now - last < 32 && !moving && !frameDirty) { request(); return; }
      const dt = last ? Math.min((now - last) / 1000, .1) : 1 / 60;
      last = now;
      if (!paused) elapsed += dt;
      const blend = media.matches ? 1 : 1 - Math.exp(-17 * dt);
      yaw = moving ? yaw + (goalYaw - yaw) * blend : goalYaw;
      pitch = moving ? pitch + (goalPitch - pitch) * blend : goalPitch;
      updateCamera(camera, yaw, pitch);
      draw(elapsed);
      frameDirty = false;
      if (moving || !paused) request();
      else last = 0;
    }
    function invalidate() { frameDirty = true; request(); }
    function setPause(value) {
      paused = value;
      last = 0;
      hero.dataset.skyPaused = String(value);
      for (const button of pauseButtons) {
        const label = value ? (button.dataset.playLabel || '播放动态封面') : (button.dataset.pauseLabel || '暂停动态封面');
        button.setAttribute('aria-pressed', String(value));
        button.setAttribute('aria-label', label);
        const text = button.querySelector('[data-sky-pause-label]');
        if (text) text.textContent = label;
      }
      for (const button of flybyButtons) {
        button.title = paused ? 'Resume and watch a new flyby' : 'Watch another plane fly past';
        button.setAttribute('aria-label', button.title);
      }
      invalidate();
    }
    function setView(x, y) {
      goalYaw = clamp(x, -limitX, limitX);
      goalPitch = clamp(y, -limitY, limitY);
      invalidate();
    }
    function resize() {
      const bounds = canvas.getBoundingClientRect();
      if (bounds.width <= 1 || bounds.height <= 1) return;
      const ratio = Math.min(window.devicePixelRatio || 1, 1.6, Math.sqrt(2250000 / (bounds.width * bounds.height)));
      const width = Math.max(1, Math.round(bounds.width * ratio));
      const height = Math.max(1, Math.round(bounds.height * ratio));
      if (width !== canvas.width || height !== canvas.height) { canvas.width = width; canvas.height = height; }
      camera.width = width; camera.height = height;
      const aspect = width / height;
      camera.halfY = Math.min(.425, .637 / aspect);
      camera.halfX = camera.halfY * aspect;
      limitY = Math.min(radians(11), radians(33.6) - Math.atan(camera.halfY));
      setView(goalYaw, goalPitch);
    }
    function release(event) {
      if (pointer === null || (event && event.pointerId !== pointer.id)) return;
      const id = pointer.id;
      pointer = null;
      hero.classList.remove('is-dragging');
      if (hero.hasPointerCapture(id)) hero.releasePointerCapture(id);
    }
    const ignored = target => target.closest('a,button,input,select,textarea,[contenteditable="true"]');
    on(hero, 'pointerdown', event => {
      if (!event.isPrimary || event.button !== 0 || ignored(event.target)) return;
      const rect = canvas.getBoundingClientRect();
      pointer = { id: event.pointerId, x: event.clientX, y: event.clientY, yaw: goalYaw, pitch: goalPitch,
        sx: 2 * Math.atan(camera.halfX) / Math.max(240, rect.width),
        sy: 2 * Math.atan(camera.halfY) / Math.max(160, rect.height) };
      hero.setPointerCapture(event.pointerId);
    });
    on(hero, 'pointermove', event => {
      if (pointer === null || event.pointerId !== pointer.id) return;
      const dx = event.clientX - pointer.x, dy = event.clientY - pointer.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) hero.classList.add('is-dragging');
      setView(pointer.yaw - dx * pointer.sx, pointer.pitch + dy * pointer.sy);
    });
    for (const event of ['pointerup', 'pointercancel', 'lostpointercapture']) on(hero, event, release);
    on(hero, 'dblclick', event => { if (!ignored(event.target)) setView(0, 0); });
    on(hero, 'keydown', event => {
      if (ignored(event.target)) return;
      const step = radians(event.shiftKey ? 9 : 4);
      const views = { ArrowLeft: [goalYaw - step, goalPitch], ArrowRight: [goalYaw + step, goalPitch],
        ArrowUp: [goalYaw, goalPitch + step], ArrowDown: [goalYaw, goalPitch - step], Home: [0, 0] };
      if (!Object.hasOwn(views, event.key)) return;
      event.preventDefault();
      setView(...views[event.key]);
    });
    for (const button of matching('[data-sky-home]')) on(button, 'click', () => setView(0, 0));
    for (const button of flybyButtons) on(button, 'click', () => {
      if (!drawPasses) return;
      drawPasses[1].launch(elapsed, camera);
      if (paused) setPause(false);
    });
    for (const button of pauseButtons) on(button, 'click', () => setPause(!paused));
    on(media, 'change', event => setPause(event.matches));
    on(document, 'visibilitychange', () => { last = 0; if (!document.hidden) invalidate(); });
    on(window, 'resize', resize);
    if ('ResizeObserver' in window) {
      resizeObserver = new ResizeObserver(resize);
      resizeObserver.observe(canvas);
    }
    if ('IntersectionObserver' in window) {
      intersection = new IntersectionObserver(([entry]) => { inView = entry.isIntersecting; last = 0; if (inView) invalidate(); });
      intersection.observe(canvas);
    }
    hero.style.touchAction = 'pan-y pinch-zoom';
    canvas.style.touchAction = 'pan-y pinch-zoom';
    if (!hero.hasAttribute('tabindex') && !canvas.hasAttribute('tabindex')) hero.tabIndex = 0;

    function state(value) {
      hero.dataset.skyState = value;
      hero.classList.toggle('is-ready', value === 'ready');
      canvas.classList.toggle('is-ready', value === 'ready');
      hero.dispatchEvent(new CustomEvent('skycoverstate', { detail: { state: value } }));
    }
    async function start() {
      const current = ++generation;
      state('loading');
      try {
        renderer = createRenderer(hero, canvas);
        const layers = await Promise.all([skyPass(renderer), window.SkyFlight.create(renderer), window.SkyGrass.create(renderer)]);
        if (signal.aborted || current !== generation || renderer.gl.isContextLost()) return;
        drawPasses = layers;
        resize();
        updateCamera(camera, yaw, pitch);
        draw(elapsed);
        state('ready');
        invalidate();
      } catch (error) {
        if (signal.aborted || current !== generation) return;
        drawPasses = null;
        state('fallback');
        console.warn('Sky cover:', error);
      }
    }
    on(canvas, 'webglcontextlost', event => {
      event.preventDefault();
      generation++;
      drawPasses = null;
      state('lost');
    });
    on(canvas, 'webglcontextrestored', start);
    instances.set(hero, () => {
      life.abort(); cancelAnimationFrame(raf); resizeObserver?.disconnect(); intersection?.disconnect();
      renderer?.gl.getExtension('WEBGL_lose_context')?.loseContext();
    });
    setPause(paused);
    start();
  }

  function scan() {
    for (const [hero, unmount] of instances) {
      if (!hero.isConnected) { unmount(); instances.delete(hero); }
    }
    document.querySelectorAll('[data-sky-cover]').forEach(hero => { if (!instances.has(hero)) mount(hero); });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', scan, { once: true });
  else queueMicrotask(scan);
  // Material for MkDocs emits on initial load and after each instant navigation.
  if (window.document$?.subscribe) window.document$.subscribe(scan);
})();
