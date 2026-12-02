(() => {
  "use strict";

  const previewTime = 9.2;
  const interval = 51;
  const wakeLifetime = 19;
  const aircraftLength = 2.36;

  // Coordinates are in the same world as the meadow. The slight approach along
  // Z changes the apparent size and speed, including when the viewer looks away.
  const flightPath = `
    uniform vec3 u_route; // y at mid-flight, climb gradient, variation between passes
    const float planeLength = ${aircraftLength.toFixed(2)};
    vec3 location(float t) {
      float x = 4.36 * (t - 9.55);
      return vec3(x, u_route.x + u_route.y * x, -43.0 + 0.065 * x);
    }
    vec3 along() {
      return normalize(vec3(1.0, u_route.y, 0.065));
    }
    vec3 across() {
      return normalize(vec3(-u_route.y, 1.0, 0.0));
    }
    float routeOpacity(float t) {
      return smoothstep(-13.0, -8.0, t) * (1.0 - smoothstep(30.0, 34.0, t));
    }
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
      vec3 p = location(u_time) + 0.5 * planeLength *
        (a_corner.x * along() + a_corner.y * across() / u_aspect);
      gl_Position = u_vp * vec4(p, 1.0);
      v_uv = 0.5 + 0.5 * a_corner;
      v_direction = p - u_eye;
    }
  `;
  const cloudOptics = `
    uniform sampler2D u_sky;
    uniform float u_clock;
    varying vec3 v_direction;
    float transmission() {
      vec3 sky = texture2D(u_sky, skyUV(v_direction, u_clock)).rgb;
      // Optical density of this daylight plate follows loss of blue chroma.
      // Thin, blue-lit cloud edges transmit more light than dense white cores.
      float blueChroma = (sky.b - sky.r) / max(sky.b, 0.02);
      return smoothstep(0.075, 0.66, blueChroma);
    }
  `;
  const planeFragment = skyProjection => `
    precision highp float;
    ${skyProjection}
    ${cloudOptics}
    uniform sampler2D u_image;
    uniform float u_visibility;
    varying vec2 v_uv;
    void main() {
      vec4 photo = texture2D(u_image, v_uv);
      if (photo.a < 0.001) discard;
      // Blue ambient light softens the underside at cruising altitude.
      vec3 color = mix(photo.rgb, vec3(0.55, 0.71, 0.83), 0.115);
      gl_FragColor = vec4(color, photo.a * u_visibility * transmission());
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
    uniform float u_release;
    varying vec4 v_wake; // signed distance from center, age, emission time, opacity
    varying vec3 v_direction;
    ${flightPath}
    ${expansion}
    void main() {
      float age = a_strip.x;
      float emitted = u_time - age;
      float pattern = emitted + u_route.z;
      float ripple = sin(pattern * 0.81 + age * 0.068)
        + 0.45 * sin(pattern * 2.07 - age * 0.041);
      float drift = age * (0.036 + 0.0030 * age) + 0.006 * age * sqrt(age) * ripple;
      float width = u_engineSpacing + 4.8 * radius(age) + 0.014 * age;
      float crossDistance = a_strip.y * width;
      vec3 p = location(emitted) - u_release * along() + across() * (drift + crossDistance);
      p.z -= age * 0.026;
      gl_Position = u_vp * vec4(p, 1.0);
      v_wake = vec4(crossDistance, age, pattern, routeOpacity(emitted));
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
      gl_FragColor = vec4(color, clamp(alpha, 0.0, 0.93) * transmission());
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

  function smoothstep(low, high, value) {
    const t = Math.max(0, Math.min(1, (value - low) / (high - low)));
    return t * t * (3 - 2 * t);
  }

  async function create(scene) {
    const { gl } = scene;
    const [image, sky] = await Promise.all([scene.texture("plane.webp"), scene.texture("sky.webp")]);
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
    const shared = ["u_vp", "u_eye", "u_time", "u_route", "u_sky", "u_clock"];
    const plane = locations(gl, aircraft, [...shared, "u_aspect", "u_visibility", "u_image"]);
    const trail = locations(gl, wake, [...shared, "u_engineSpacing", "u_release"]);

    // Fractional measurements from the cropped, nose-right photographic plate.
    const aspect = 1242 / 1015;
    const engineSpacing = aircraftLength * 0.129;
    const release = aircraftLength * 0.085;

    function bind(buffer, attribute) {
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.enableVertexAttribArray(attribute);
      gl.vertexAttribPointer(attribute, 2, gl.FLOAT, false, 0, 0);
    }

    function route(uniform, flight) {
      gl.uniform3f(uniform, 4.5 + 1.1 * Math.sin(flight * 1.93),
        0.18 + 0.047 * Math.sin(flight * 2.72), (flight % 503) * 13.73);
    }

    function cameraUniforms(pass, camera, time) {
      gl.uniformMatrix4fv(pass.u_vp, false, camera.vp);
      gl.uniform3fv(pass.u_eye, camera.position);
      gl.uniform1f(pass.u_clock, time);
      gl.uniform1i(pass.u_sky, 1);
    }

    function drawWake(phase, flight, camera, time) {
      gl.useProgram(wake);
      cameraUniforms(trail, camera, time);
      gl.uniform1f(trail.u_engineSpacing, engineSpacing);
      gl.uniform1f(trail.u_release, release);
      gl.uniform1f(trail.u_time, phase);
      route(trail.u_route, flight);
      bind(plume, aStrip);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, strip.length / 2);
      gl.disableVertexAttribArray(aStrip);
    }

    return function draw(time, camera) {
      const flight = Math.floor((time + 15) / interval);
      const phase = time - flight * interval;
      const visibility = smoothstep(-13, -8, phase) * (1 - smoothstep(30, 34, phase));
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, sky);
      gl.activeTexture(gl.TEXTURE0);
      if (phase < 3) drawWake(phase + interval, flight - 1, camera, time);
      drawWake(phase, flight, camera, time);
      if (visibility > 0) {
        gl.useProgram(aircraft);
        cameraUniforms(plane, camera, time);
        gl.uniform1f(plane.u_time, phase);
        gl.uniform1f(plane.u_aspect, aspect);
        gl.uniform1f(plane.u_visibility, visibility);
        gl.uniform1i(plane.u_image, 0);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, image);
        route(plane.u_route, flight);
        bind(sprite, aSprite);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        gl.disableVertexAttribArray(aSprite);
      }
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, null);
      gl.activeTexture(gl.TEXTURE0);
    };
  }
  window.SkyFlight = { create, previewTime };
})();
