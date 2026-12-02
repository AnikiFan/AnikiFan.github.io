(() => {
  "use strict";

  const wakeLifetime = 19;
  const aircraftLength = 1.78;
  const maxFlights = 12;

  const flightPath = `
    uniform vec3 u_origin, u_velocity, u_wing;
    vec3 location(float t) { return u_origin + t * u_velocity; }
    vec3 along() { return normalize(u_velocity); }
    vec3 across() { return u_wing; }
  `;

  const planeVertex = `
    attribute vec2 a_corner;
    uniform mat4 u_vp;
    uniform vec3 u_eye;
    uniform float u_time;
    uniform float u_aspect;
    varying vec2 v_uv;
    varying vec3 v_direction;
    ${flightPath}
    void main() {
      vec3 p = location(u_time) + 0.5 * ${aircraftLength.toFixed(2)} *
        (a_corner.x * along() + a_corner.y * across() / u_aspect);
      gl_Position = u_vp * vec4(p, 1.0);
      v_uv = 0.5 + 0.5 * a_corner;
      v_direction = p - u_eye;
    }
  `;
  const cloudOptics = `
    uniform sampler2D u_mask;
    uniform float u_clock, u_haze;
    varying vec3 v_direction;
    float transmission(vec2 uv) {
      // The calibrated optical matte is registered to the sky photograph.
      // Light passes through wisps, then falls off rapidly in dense cloud.
      float density = texture2D(u_mask, uv).r;
      float thickness = density / max(0.01, 1.0 - density);
      return exp(-mix(1.35, 2.2, u_haze) * thickness);
    }
  `;
  const planeFragment = skyProjection => `
    precision highp float;
    ${skyProjection}
    ${cloudOptics}
    uniform sampler2D u_image, u_sky;
    uniform float u_horizonFade;
    varying vec2 v_uv;
    void main() {
      vec4 photo = texture2D(u_image, v_uv);
      if (photo.a < 0.001) discard;
      vec2 uv = skyUV(v_direction, u_clock);
      float clear = transmission(uv);
      vec3 airlight = texture2D(u_sky, uv).rgb;
      float scatter = 0.075 + 0.14 * u_haze + 0.19 * (1.0 - clear);
      gl_FragColor = vec4(mix(photo.rgb, airlight, scatter), photo.a * clear * u_horizonFade);
    }
  `;

  const expansion = `
    float radius(float age) {
      return 0.050 + 0.031 * age + 0.21 * smoothstep(1.8, 5.8, age)
           + 0.22 * smoothstep(4.3, 12.0, age);
    }
  `;
  const wakeVertex = `
    attribute vec2 a_strip; // age since emission in seconds, signed edge
    uniform mat4 u_vp;
    uniform vec3 u_eye;
    uniform float u_time;
    uniform float u_engineSpacing;
    uniform float u_release, u_seed, u_duration;
    varying vec4 v_wake; // signed distance from center, age, emission time, opacity
    varying vec3 v_direction;
    ${flightPath}
    ${expansion}
    void main() {
      float age = a_strip.x;
      float emitted = u_time - age;
      float pattern = emitted + u_seed;
      float ripple = sin(pattern * 0.81 + age * 0.068)
        + 0.45 * sin(pattern * 2.07 - age * 0.041);
      float drift = age * (0.036 + 0.0030 * age) + 0.006 * age * sqrt(age) * ripple;
      float width = u_engineSpacing + 4.8 * radius(age) + 0.014 * age;
      float crossDistance = a_strip.y * width;
      vec3 p = location(emitted) - u_release * along() + across() * (drift + crossDistance);
      p.z -= age * 0.026;
      gl_Position = u_vp * vec4(p, 1.0);
      float emission = smoothstep(0.0, 0.6, emitted)
        * (1.0 - smoothstep(u_duration - 5.0, u_duration, emitted));
      v_wake = vec4(crossDistance, age, pattern, emission);
      v_direction = p - u_eye;
    }
  `;

  const wakeFragment = skyProjection => `
    precision highp float;
    ${skyProjection}
    ${cloudOptics}
    uniform float u_engineSpacing;
    varying vec4 v_wake;
    ${expansion}
    float hash(vec2 p) {
      vec3 h = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
      h += dot(h, h.yzx + 33.33);
      return fract((h.x + h.y) * h.z);
    }
    float noise(vec2 p) {
      vec2 i = floor(p);
      vec2 f = fract(p);
      vec2 u = f * f * (3.0 - 2.0 * f);
      return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
                 mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0)), u.x), u.y);
    }
    void main() {
      float y = v_wake.x, age = v_wake.y, emitted = v_wake.z;
      float spread = radius(age);
      float billow = smoothstep(0.14, 4.8, age);
      float separation = u_engineSpacing + 0.08 * (1.0 - exp(-0.30 * age));
      // Noise travels with each parcel, so older breaks in the trail stay in the
      // same part of the sky as new condensation forms at the moving engines.
      vec2 field = vec2(emitted * 2.45, y * 2.0 - age * 0.046);
      float coarse = noise(field);
      float fine = noise(field * 2.75 + vec2(16.2, 6.3));
      float moisture = noise(vec2(emitted * 1.27, age * 0.067 + 2.1));
      float topMotion = noise(vec2(emitted * 4.2 + 1.9, age * 0.083));
      float lowerMotion = noise(vec2(emitted * 3.9 + 18.1, age * 0.078));
      vec2 centers = vec2(separation, -separation);
      centers += (vec2(topMotion, lowerMotion) - 0.5) * spread * 1.52 * billow;
      float texture = (coarse * 0.65 + fine * 0.35 - 0.5) * billow;
      vec2 distance = (y - centers) / (spread * (1.0 + texture * 1.04));
      vec2 core = exp(-distance * distance);
      vec2 fringe = exp(-distance * distance * 0.35);
      vec2 lanes = core * 0.82 + fringe * 0.18;
      float density = 1.0 - (1.0 - lanes.x) * (1.0 - lanes.y);
      float quiet = smoothstep(1.4, 11.5, age);
      float patches = mix(1.0, 0.34 + 0.78 * moisture, quiet);
      patches *= mix(1.0, 0.53 + 0.67 * smoothstep(0.15, 0.76, coarse * 0.65 + fine * 0.35),
                     smoothstep(1.2, 5.2, age));
      float freshness = mix(0.84, 0.47, smoothstep(0.55, 6.2, age));
      float extinction = 1.0 - smoothstep(7.6, ${wakeLifetime.toFixed(1)}, age);
      float alpha = density * patches * freshness * extinction * v_wake.w
                  * smoothstep(0.0, 0.075, age) * (1.0 + texture * 0.82);
      float light = clamp(0.57 + 0.34 * density + texture * 0.70
                          + 0.05 * clamp(y / max(spread, 0.01), -1.0, 1.0), 0.0, 1.0);
      vec3 color = mix(vec3(0.81, 0.86, 0.92), vec3(1.0, 0.985, 0.956), light);
      if (alpha < 0.001) discard;
      gl_FragColor = vec4(color, clamp(alpha, 0.0, 0.93) * transmission(skyUV(v_direction, u_clock)));
    }
  `;

  function mesh(gl, points) {
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(points), gl.STATIC_DRAW);
    return buffer;
  }

  function locations(gl, program, names) {
    return Object.fromEntries(names.map(name => [name, gl.getUniformLocation(program, name)]));
  }

  const between = (min, max) => min + (max - min) * Math.random();
  const clamp = (v, min, max) => Math.min(max, Math.max(min, v));
  const unit = v => {
    const length = Math.hypot(...v);
    return v.map(n => n / length);
  };
  const cross = (a, b) => [
    a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]
  ];

  function route(time, camera, direction, entryY) {
    const { right, up, forward, position, halfX, halfY } = camera;
    const depth = between(39, 77);
    const speed = between(2.55, 3.95);
    // Sample a diagonal that can traverse the entire camera frame from this
    // entrance. Narrow vertical views admit steeper apparent headings.
    const aspect = halfY / (2 * halfX);
    const slope = between(Math.max(-0.55, (-0.86 - entryY) * aspect),
      Math.min(0.55, (0.9 - entryY) * aspect));
    const recession = between(-0.12, 0.16);
    const heading = unit([0,1,2].map(i => direction * right[i] + slope * up[i] + recession * forward[i]));
    const velocity = heading.map(n => n * speed);
    const wingLevel = unit(cross(heading, forward));
    const wingNormal = cross(heading, wingLevel);
    const bank = between(-0.16, 0.16);
    const wing = wingLevel.map((n, i) => n * Math.cos(bank) + wingNormal[i] * Math.sin(bank));

    // Start the entire fuselage outside the current view, including a turned
    // camera. The first visible pixels are the nose crossing the actual edge.
    const lead = aircraftLength * 0.6 / speed + between(0.25, 0.55);
    const origin = [0,1,2].map(i => position[i] + depth * (forward[i]
      - direction * halfX * right[i] + entryY * halfY * up[i]) - lead * velocity[i]);
    const crossTime = 2 * depth * halfX / Math.abs(velocity.reduce((v,n,i) => v + n * right[i], 0));
    // Follow the plane past the reachable view. Long, receding approaches
    // dissolve into atmospheric haze. Their last deposited vapour lives on.
    const side = Math.sign(velocity[0]);
    const boundaryRate = side * velocity[0] + 1.48 * velocity[2];
    const toHorizon = -(side * origin[0] + 1.48 * origin[2]) / Math.max(0.1, boundaryRate);
    const duration = Math.min(85, toHorizon + 6);
    return { start: time, origin, velocity, wing, duration, crossTime, depth,
      entryY, direction, haze: (depth - 39) / 38, seed: between(0, 480) };
  }

  function cloudMap(image) {
    const canvas = document.createElement("canvas");
    canvas.width = 144;
    canvas.height = 96;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    // Coarse directional reading for choosing an approach through an opening.
    // Actual per-pixel occlusion always uses the moving high-resolution matte.
    return (flight, age, camera) => {
      const ray = flight.origin.map((n,i) => n + age * flight.velocity[i] - camera.position[i]);
      let u = 0.5 + Math.atan2(ray[0], -ray[2]) / 2.02458;
      let v = 0.5 + Math.asin(ray[1] / Math.hypot(...ray)) / 1.20428;
      const seconds = flight.start + age;
      const layer = clamp((v + 0.14 * Math.sin(u * 5.1) - 0.2) / 0.6, 0, 1);
      const weight = layer * layer * (3 - 2 * layer);
      u += (1 - weight) * 0.008 * Math.sin(seconds * 0.027) + weight * 0.015 * Math.sin(seconds * 0.022);
      v += 0.004 * (Math.sin(seconds * 0.022 + u * 5) - Math.sin(u * 5));
      const x = clamp(Math.floor(u * canvas.width), 0, canvas.width - 1);
      const y = clamp(Math.floor((1 - v) * canvas.height), 0, canvas.height - 1);
      return data[4 * (y * canvas.width + x)] / 255;
    };
  }

  function chooseRoute(time, camera, flights, density) {
    const last = flights.filter(f => time - f.start < 9);
    let direction = Math.random() < 0.5 ? -1 : 1;
    if (last.length >= 2 && last.every(f => f.direction === last[0].direction)) {
      direction = -last[0].direction;
    }
    let best, lowest = Infinity;
    // Pick the bearing before consulting the matte. Otherwise a clear left
    // half could make every single aircraft fly east for the entire visit.
    const windows = 20;
    for (let i = 0; i < windows; i++) {
      const entryY = -0.82 + 1.68 * (i + Math.random()) / windows;
      const f = route(time, camera, direction, entryY);
      let cost = Math.random() * 0.65;
      if (density) {
        const edge = density(f, 1.0, camera);
        const near = density(f, 1.8, camera);
        const opening = density(f, 3.1, camera);
        const middle = density(f, f.crossTime * 0.48 + 0.8, camera);
        const late = density(f, f.crossTime * 0.78 + 0.8, camera);
        cost += edge + 0.95 * near + 0.65 * opening + Math.min(near, opening);
        cost -= 0.48 * (Math.max(middle, late) - Math.min(near, middle, late));
      }
      for (const existing of last) {
        if (existing.direction === f.direction) {
          cost += 0.95 * Math.max(0, 1 - Math.abs(existing.entryY - f.entryY) * 2.0);
        }
      }
      if (cost < lowest) { lowest = cost; best = f; }
    }
    return best;
  }

  async function create(scene) {
    const { gl } = scene;
    const [image, sky, mask, density] = await Promise.all([
      scene.texture("plane.webp"), scene.texture("sky.webp"), scene.texture("cloud-mask.webp"),
      scene.image ? scene.image("cloud-mask.webp").then(cloudMap).catch(() => null) : null
    ]);
    // The square texture stretches back to its photographed aspect on the quad.
    // Filter across levels so the narrow wings stay stable at subpixel angles.
    const previousTexture = gl.getParameter(gl.TEXTURE_BINDING_2D);
    gl.bindTexture(gl.TEXTURE_2D, image);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.bindTexture(gl.TEXTURE_2D, previousTexture);
    const aircraft = scene.program(planeVertex, planeFragment(scene.skyProjection));
    const wake = scene.program(wakeVertex, wakeFragment(scene.skyProjection));
    const previousBuffer = gl.getParameter(gl.ARRAY_BUFFER_BINDING);
    const sprite = mesh(gl, [-1,-1, 1,-1, -1,1, 1,1]);
    const strip = [];
    const steps = 192;
    for (let i = 0; i <= steps; i++) {
      const age = wakeLifetime * Math.pow(i / steps, 1.26);
      strip.push(age, -1, age, 1);
    }
    const plume = mesh(gl, strip);
    gl.bindBuffer(gl.ARRAY_BUFFER, previousBuffer);
    const aSprite = gl.getAttribLocation(aircraft, "a_corner");
    const aStrip = gl.getAttribLocation(wake, "a_strip");
    const shared = ["u_vp", "u_eye", "u_time", "u_origin", "u_velocity", "u_wing",
      "u_mask", "u_clock", "u_haze"];
    const plane = locations(gl, aircraft, [...shared, "u_sky", "u_aspect", "u_image", "u_horizonFade"]);
    const trail = locations(gl, wake, [...shared, "u_engineSpacing", "u_release", "u_seed", "u_duration"]);

    // Fractional measurements from the cropped, nose-right photographic plate.
    const aspect = 1242 / 1015;
    const engineSpacing = aircraftLength * 0.129;
    const release = aircraftLength * 0.085;

    function bind(buffer, attribute) {
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.enableVertexAttribArray(attribute);
      gl.vertexAttribPointer(attribute, 2, gl.FLOAT, false, 0, 0);
    }

    function uniforms(pass, camera, time, f) {
      gl.uniformMatrix4fv(pass.u_vp, false, camera.vp);
      gl.uniform3fv(pass.u_eye, camera.position);
      gl.uniform3fv(pass.u_origin, f.origin);
      gl.uniform3fv(pass.u_velocity, f.velocity);
      gl.uniform3fv(pass.u_wing, f.wing);
      gl.uniform1f(pass.u_time, time - f.start);
      gl.uniform1f(pass.u_haze, f.haze);
      gl.uniform1f(pass.u_clock, time);
      gl.uniform1i(pass.u_mask, 2);
    }

    function drawFlight(f, time, camera) {
      gl.useProgram(wake);
      uniforms(trail, camera, time, f);
      gl.uniform1f(trail.u_engineSpacing, engineSpacing);
      gl.uniform1f(trail.u_release, release);
      gl.uniform1f(trail.u_seed, f.seed);
      gl.uniform1f(trail.u_duration, f.duration);
      bind(plume, aStrip);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, strip.length / 2);
      gl.disableVertexAttribArray(aStrip);

      if (time - f.start > f.duration) return;
      gl.useProgram(aircraft);
      uniforms(plane, camera, time, f);
      gl.uniform1f(plane.u_aspect, aspect);
      const horizon = clamp((f.duration - (time - f.start)) / 5, 0, 1);
      gl.uniform1f(plane.u_horizonFade, horizon * horizon * (3 - 2 * horizon));
      gl.uniform1i(plane.u_image, 0);
      gl.uniform1i(plane.u_sky, 1);
      bind(sprite, aSprite);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      gl.disableVertexAttribArray(aSprite);
    }

    let flights = [];
    let nextAutomatic = 2.5;
    function launch(time, camera) {
      if (flights.length >= maxFlights) return false;
      flights.push(chooseRoute(time, camera, flights, density));
      flights.sort((a,b) => b.depth - a.depth);
      return true;
    }

    function draw(time, camera) {
      flights = flights.filter(f => time - f.start < f.duration + wakeLifetime);
      if (time >= nextAutomatic) {
        launch(time, camera);
        nextAutomatic = time + between(45, 75);
      }
      if (!flights.length) return;
      gl.activeTexture(gl.TEXTURE2);
      gl.bindTexture(gl.TEXTURE_2D, mask);
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, sky);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, image);
      for (const f of flights) drawFlight(f, time, camera);
    }
    draw.launch = launch;
    return draw;
  }
  window.SkyFlight = { create };
})();
