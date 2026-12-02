// Record the flight layer's render commands so its scheduling and projection
// can be exercised without a GPU or a network connection.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

const script = readFileSync(join(__dirname, '../docs/javascripts/sky-cover/flight.js'), 'utf8');
const dot = (a, b) => a.reduce((sum, value, i) => sum + value * b[i], 0);

async function makeScene(densityAt) {
  const passes = [];
  let currentProgram;
  const gl = {
    getUniformLocation: (_, name) => name,
    getAttribLocation: () => 0,
    getParameter: () => null,
    createBuffer: () => ({}),
    useProgram(program) { currentProgram = program; },
    uniform1f(name, value) { currentProgram[name] = value; },
    uniform3fv(name, value) { currentProgram[name] = Array.from(value); },
    drawArrays(_, __, count) { passes.push({count, ...currentProgram}); }
  };
  for (const name of ['activeTexture', 'bindBuffer', 'bindTexture', 'bufferData',
    'disableVertexAttribArray', 'enableVertexAttribArray', 'generateMipmap',
    'texParameteri', 'uniform1i', 'uniformMatrix4fv', 'vertexAttribPointer']) {
    gl[name] = () => {};
  }
  let seed = 300519;
  const math = Object.create(Math);
  math.random = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 2**32;
  };
  const context = {window: {}, Math: math};
  if (densityAt) {
    context.document = {
      createElement: () => ({
        getContext: () => ({
          drawImage() {},
          getImageData(x, y, width, height) {
            const data = new Uint8Array(width * height * 4);
            for (let row = 0; row < height; row++) {
              for (let col = 0; col < width; col++) data[4 * (row * width + col)] = densityAt(col / width, row / height);
            }
            return {data};
          }
        })
      })
    };
  }
  vm.runInNewContext(script, context);
  const flight = await context.window.SkyFlight.create({
    gl, program: () => ({}), texture: async () => ({}), skyProjection: '',
    image: densityAt ? async () => ({}) : undefined
  });
  return {
    launch: flight.launch,
    frame(time, camera) {
      passes.length = 0;
      flight(time, camera);
      return {planes: passes.filter(p => p.count === 4), trails: passes.filter(p => p.count > 4)};
    }
  };
}

// A reclining viewer has already turned. Origin and heading are in world space.
function camera(halfX, halfY) {
  const angle = 0.31;
  return {position: [.03, 0, .005], right: [Math.cos(angle), 0, Math.sin(angle)],
    up: [0, 1, 0], forward: [Math.sin(angle), 0, -Math.cos(angle)],
    vp: new Float32Array(16), halfX, halfY};
}

function screenPosition(plane, age, camera) {
  const delta = plane.u_origin.map((p, i) => p + age * plane.u_velocity[i] - camera.position[i]);
  const depth = dot(delta, camera.forward);
  return [dot(delta, camera.right) / (depth * camera.halfX), dot(delta, camera.up) / (depth * camera.halfY)];
}

for (const [size, view] of [['desktop', camera(.637, .36)], ['phone', camera(.225, .425)]]) {
  test(size + ' flybys enter the turned view, coexist, and leave independent trails', async () => {
    const scene = await makeScene();
    assert.equal(scene.launch(0, view), true);
    const original = scene.frame(1.3, view);
    assert.equal(original.planes.length, 1);
    assert.equal(original.trails.length, 1);

    for (let i = 0; i < 5; i++) assert.equal(scene.launch(1.3, view), true);
    const joined = scene.frame(1.3, view);
    assert.equal(joined.planes.length, 6);
    assert.equal(joined.trails.length, 6);
    assert.ok(joined.planes.some(p => JSON.stringify(p) === JSON.stringify(original.planes[0])));
    assert.ok(joined.trails.some(p => JSON.stringify(p) === JSON.stringify(original.trails[0])));
    for (const p of joined.planes) {
      assert.ok(Math.abs(screenPosition(p, 0, view)[0]) > 1, 'initial position outside current view');
      assert.ok(screenPosition(p, 1.35, view).every(n => Math.abs(n) < 1), 'visible shortly after launch');
    }
    const signedHeadings = joined.planes.map(p => Math.sign(dot(p.u_velocity, view.right)));
    assert.equal(new Set(signedHeadings).size, 2);
    assert.ok(new Set(joined.planes.map(p => p.u_origin[2])).size > 1);
    assert.ok(new Set(joined.planes.map(p => dot(p.u_velocity, view.up))).size > 1);

    const end = original.trails[0].u_duration;
    const matchesOriginal = p => p.u_origin.every((value, i) => value === original.planes[0].u_origin[i]);
    const after = scene.frame(end + 0.1, view);
    assert.equal(after.planes.some(matchesOriginal), false);
    assert.equal(after.trails.some(matchesOriginal), true);
    assert.equal(scene.frame(end + 30, view).trails.some(matchesOriginal), false);
  });
}

test('clouds concentrated on one side still allow flights from both bearings', async () => {
  const scene = await makeScene(x => x >= .5 ? 215 : 0);
  const view = {...camera(.637, .36), right: [1,0,0], forward: [0,0,-1], position: [0,0,0]};
  let fromLeft = 0;
  const samples = 48;
  for (let i = 0; i < samples; i++) {
    const time = i * 200;
    const baseline = scene.frame(time, view).planes;
    assert.equal(scene.launch(time, view), true);
    const next = scene.frame(time, view).planes.find(p =>
      baseline.every(old => old.u_origin.some((n, axis) => n !== p.u_origin[axis])));
    if (dot(next.u_velocity, view.right) > 0) fromLeft++;
  }
  assert.ok(fromLeft > samples / 5 && samples - fromLeft > samples / 5);
});
