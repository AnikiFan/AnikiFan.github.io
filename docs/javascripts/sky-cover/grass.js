/* Segmented photographic grasses. Heights and roots are framed for the resting
   view; the camera subsequently moves past their actual positions in metres. */
(() => {
  'use strict';

  // x, y, width, height (pixels in the 2048² atlas), stem position at the base.
  const plants = {
    wildOat: [9, 9, 315, 985, .121], foxtail: [466, 9, 257, 992, .272],
    meadowPanicle: [800, 9, 390, 1000, .349], brome: [1318, 9, 184, 1001, .410],
    sunOat: [9, 1043, 556, 421, .955], blade: [580, 1043, 372, 261, .962],
    silver: [959, 1043, 188, 207, .061], softSilver: [1160, 1043, 188, 207, .061],
    softLeaf: [1370, 1043, 372, 261, .962], softFoxtail: [1735, 9, 257, 992, .272]
  };

  // Species, root x/y, actual distance, framed height, resting lean (radians),
  // handedness, and tip flexibility. Depth order is significant for transparency.
  const meadow = [
    ['brome', -1.67, -1.42, 4.28, 1.36,  .29,  1, .037],
    ['meadowPanicle', -.82,-1.40, 4.10, .57,  .27, -1, .057],
    ['brome', -.51,-1.47, 3.91, .63, -.13,  1, .050],
    ['silver', -.94,-1.40, 3.76, .60, -.22,  1, .066],
    ['wildOat', .42,-1.38, 3.67, .60, -.07, -1, .072],
    ['meadowPanicle', 1.13,-1.44, 3.57, .99, -.31,  1, .063],
    ['brome', .19,-1.35, 3.45, .52,  .10,  1, .048],
    ['foxtail', -.67,-1.41, 3.31, .57, -.26,  1, .045],
    ['meadowPanicle', 1.78,-1.28, 3.23, 2.03, -.34, -1, .042],
    ['wildOat', -.99,-1.23, 3.12, .71,  .16,  1, .069],
    ['meadowPanicle', .77,-1.44, 3.01, .77,  .33, -1, .049],
    ['brome', 1.47,-1.19, 2.91, 2.59, -.38,  1, .040],
    ['silver', 1.18,-1.36, 2.84, .87, -.19, -1, .069],
    ['foxtail', -1.54,-1.39, 2.70, 1.75, .34,  1, .053],
    ['brome', -.34,-1.37, 2.57, .53, .06, -1, .073],
    ['silver', -1.02,-1.22, 2.38, .66, -.10,  1, .065],
    ['wildOat', 1.43,-1.23, 2.29, 1.61, -.36, -1, .058],
    ['blade', -.01,-1.25, 2.11, .70, -.10,  1, .080],
    ['meadowPanicle', -.40,-1.48, 1.97, .72, .24,  1, .070],
    ['sunOat', .89,-1.25, 1.82, 1.15, -.015, 1, .065],
    ['blade', .61,-1.27, 1.69, .66, .10, -1, .080],
    ['softSilver', -.81,-1.31, 1.49, .71, .15, 1, .084],
    ['softLeaf', 1.31,-1.28, 1.32, 1.18, .09, 1, .075],
    ['softFoxtail', -1.46,-1.54, 1.19, 1.25, .25, 1, .066],
    ['softSilver', 1.61,-1.18, 1.07, 1.56, -.54,-1, .064],
    ['softLeaf', -1.30,-1.44, .91, 1.16, -.23,-1, .086],
    ['softLeaf', 1.79,-1.35, .81, 1.95, -.08, 1, .055],
    // Peripheral stems enter the field during wider turns.
    ['meadowPanicle', -1.98,-1.35, 2.65, 1.98, .07, 1, .063],
    ['sunOat', -2.19,-1.33, 2.20, 1.25, .13, -1, .072],
    ['brome', 2.02,-1.28, 2.41, 2.04, -.13, -1, .048]
  ].sort((a,b) => b[3]-a[3]);

  const vertexShader = `
    attribute vec2 aTexCoord;
    attribute vec3 aLocal; // signed width, height above the texture base, width fraction
    attribute vec4 aRoot; // root x, root y, depth, height
    attribute vec4 aWind; // natural lean, flexibility, individual phase, portrait framing
    uniform mat4 uVP;
    uniform vec2 uHalf;
    uniform float uTime;
    varying mediump vec2 vUV;
    void main() {
      float t = aLocal.y;
      float aspect = uHalf.x/uHalf.y;
      float size = mix(.60, 1., smoothstep(.70, 1.60, aspect));
      float edgeOffset = aWind.w * (1. - smoothstep(.68, 1.45, aspect));
      float phase = aWind.z;
      float gust = sin(uTime*.91 - aRoot.x*.98 + aRoot.z*.34);
      gust += .36*sin(uTime*1.57 - aRoot.x*1.42 + .32*phase);
      // Fine response at the crown; neighbouring stems share the slower gust.
      float flex = pow(clamp((t+.38)/1.38, 0., 1.), 1.48);
      float fine = sin(uTime*2.15 + phase + 1.4*t + aLocal.z*.35);
      float bend = aWind.x + flex*aWind.y*(gust + .24*fine);
      float cs = cos(bend), sn = sin(bend);
      vec2 pose = vec2(aLocal.x*cs + t*sn, t*cs - aLocal.x*sn);
      float distance = aRoot.z;
      float worldHeight = uHalf.y*distance*aRoot.w*size;
      vec3 root = vec3((aRoot.x + edgeOffset)*uHalf.x*distance, aRoot.y*uHalf.y*distance, -distance);
      // Plant planes have subtly different azimuths and retain them as the viewer turns.
      float azimuth = .17*sin(phase*2.3);
      vec3 p = root + vec3(pose.x*cos(azimuth), pose.y, pose.x*sin(azimuth))*worldHeight;
      p.z += worldHeight*flex*aWind.y*.44*sin(.83*uTime + phase*.63);
      gl_Position = uVP*vec4(p,1.);
      vUV = aTexCoord;
    }`;
  const fragmentShader = `
    precision mediump float;
    uniform sampler2D uAtlas;
    varying mediump vec2 vUV;
    void main() {
      vec4 s = texture2D(uAtlas, vUV);
      if (s.a < .008) discard;
      gl_FragColor = s;
    }`;

  function makeMesh() {
    const data = [], indices = [];
    // Long roots extend below the image crop so looking down never reveals their ends.
    const rows = [-1.48,-.65,-.25,0,...Array.from({length:20}, (_,k) => (k+1)/20)];
    const columns = 5;
    meadow.forEach(([name,x,y,z,height,lean,hand,flexibility], i) => {
      const [tx,ty,w,h,pivot] = plants[name];
      const vStart = data.length/13;
      const phase = (i*2.399963 + .79)%6.2832;
      const broadLeaf = w/h > .70;
      const edgeOffset = Math.sign(x)*Math.min(1,Math.max(0,(Math.abs(x)-.48)/.57))
        *(broadLeaf ? 1.00 : (name === 'softFoxtail' || name === 'foxtail') ? .45 : .06);
      const slope = name === 'sunOat' ? -.74 : (name === 'blade' || name === 'softLeaf') ? -.66 :
        (name === 'silver' || name === 'softSilver') ? .28 : .02;
      for (let row=0; row<rows.length; row++) {
        const t = rows[row];
        for (let j=0; j<columns; j++) {
          const s = j/(columns-1);
          const along = hand*((s-pivot)*w/h + Math.min(0,t)*slope);
          const u = (tx+.5+s*(w-1))/2048;
          // Pack rows top-down in the source file; the WebGL loader flips on upload.
          const v = 1-(ty+1.5+(1-Math.max(0,t))*(h-4))/2048;
          data.push(u,v, along,t,s, x,y,z,height, lean,flexibility,phase,edgeOffset);
          if (j<columns-1 && row<rows.length-1) {
            const a = vStart+row*columns+j;
            indices.push(a,a+1,a+columns,a+1,a+columns+1,a+columns);
          }
        }
      }
    });
    return [new Float32Array(data), new Uint16Array(indices)];
  }

  async function create(scene) {
    const gl = scene.gl;
    const texture = await scene.texture('grass-atlas.webp');
    gl.bindTexture(gl.TEXTURE_2D,texture);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
    const program = scene.program(vertexShader,fragmentShader);
    const [vertices,indices] = makeMesh();
    const buffer = gl.createBuffer(), indexBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
    gl.bufferData(gl.ARRAY_BUFFER,vertices,gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,indexBuffer);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,indices,gl.STATIC_DRAW);
    const attributes = [['aTexCoord',2,0],['aLocal',3,2],['aRoot',4,5],['aWind',4,9]]
      .map(([name,size,offset]) => [gl.getAttribLocation(program,name),size,4*offset]);
    const vp = gl.getUniformLocation(program,'uVP'), half = gl.getUniformLocation(program,'uHalf');
    const time = gl.getUniformLocation(program,'uTime'), atlas = gl.getUniformLocation(program,'uAtlas');
    return (seconds,camera) => {
      gl.useProgram(program);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
      gl.disable(gl.CULL_FACE);
      gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,indexBuffer);
      for (const [loc,size,offset] of attributes) {
        gl.enableVertexAttribArray(loc);
        gl.vertexAttribPointer(loc,size,gl.FLOAT,false,52,offset);
      }
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D,texture);
      gl.uniform1i(atlas,0);
      gl.uniformMatrix4fv(vp,false,camera.vp);
      gl.uniform2f(half,camera.halfX,camera.halfY);
      gl.uniform1f(time,seconds);
      gl.drawElements(gl.TRIANGLES,indices.length,gl.UNSIGNED_SHORT,0);
      for (const [loc] of attributes) gl.disableVertexAttribArray(loc);
    };
  }
  window.SkyGrass = { create };
})();
