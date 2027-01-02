// A small GLB reader for the files PHLASMA writes: meshes, node transforms and custom vertex attributes. The page's content policy
// has no import map, so three's own loader (which imports "three" by name) can't be used here.
import { BufferAttribute, BufferGeometry, Color, Matrix4, Quaternion, Vector3 } from '/vendor/three.module.js';

const KIND = { 5120: Int8Array, 5121: Uint8Array, 5122: Int16Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array };
const SIZE = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4, MAT4: 16 };

export function parseGLB(buf) {
  const dv = new DataView(buf);
  if (dv.getUint32(0, true) !== 0x46546c67) throw new Error('not a GLB');
  let at = 12, json, bin;
  while (at < buf.byteLength) {
    const n = dv.getUint32(at, true), type = dv.getUint32(at + 4, true);
    if (type === 0x4e4f534a) json = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, at + 8, n)));
    else if (type === 0x004e4942) bin = { at: at + 8 };
    at += 8 + n;
  }
  const read = (i) => {
    const a = json.accessors[i], v = json.bufferViews[a.bufferView], T = KIND[a.componentType], n = SIZE[a.type];
    const start = bin.at + (v.byteOffset || 0) + (a.byteOffset || 0), stride = v.byteStride;
    if (stride && stride !== n * T.BYTES_PER_ELEMENT) {
      const out = new T(a.count * n);
      for (let k = 0; k < a.count; k++) out.set(new T(buf.slice(start + k * stride, start + k * stride + n * T.BYTES_PER_ELEMENT)), k * n);
      return new BufferAttribute(out, n, a.normalized);
    }
    return new BufferAttribute(new T(buf.slice(start, start + a.count * n * T.BYTES_PER_ELEMENT)), n, a.normalized);
  };
  const meshes = [];
  const walk = (i, up) => {
    const nd = json.nodes[i], m = new Matrix4();
    if (nd.matrix) m.fromArray(nd.matrix);
    else m.compose(new Vector3(...(nd.translation || [0, 0, 0])), new Quaternion(...(nd.rotation || [0, 0, 0, 1])), new Vector3(...(nd.scale || [1, 1, 1])));
    m.premultiply(up);
    if (nd.mesh != null) for (const p of json.meshes[nd.mesh].primitives) {
      const g = new BufferGeometry();
      for (const [name, a] of Object.entries(p.attributes)) g.setAttribute({ POSITION: 'position', NORMAL: 'normal', TEXCOORD_0: 'uv', COLOR_0: 'color' }[name] || name.toLowerCase(), read(a));
      if (p.indices != null) g.setIndex(read(p.indices));
      if (!g.getAttribute('normal')) g.computeVertexNormals();
      g.applyMatrix4(m);
      const c = json.materials?.[p.material]?.pbrMetallicRoughness?.baseColorFactor;
      g.userData.color = c ? new Color(c[0], c[1], c[2]) : null;
      meshes.push(g);
    }
    for (const c of nd.children || []) walk(c, m);
  };
  for (const r of json.scenes?.[json.scene || 0]?.nodes || json.nodes.map((_, i) => i)) walk(r, new Matrix4());
  return meshes;
}

const cache = new Map();
export async function loadGLB(url) {
  if (!cache.has(url)) {
    if (cache.size > 60) cache.delete(cache.keys().next().value);
    const job = fetch(url).then((r) => { if (!r.ok) throw new Error('missing'); return r.arrayBuffer(); }).then(parseGLB);
    job.catch(() => cache.delete(url));
    cache.set(url, job);
  }
  return cache.get(url);
}
