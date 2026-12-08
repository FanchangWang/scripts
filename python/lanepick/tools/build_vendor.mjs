// 把页面用到的 3D / 动画依赖打包成一个自执行的 vendor.js（挂在 window 上），
// 由 tools/build_page.py 内联进 index.html，使成品不再依赖任何 CDN。
//
// 依赖版本与 template.html 里原来的 importmap 保持一致：
//   three 0.187.0 + postprocessing 附加模块、gsap 3.15.1
//
// 用法（只有升级依赖时才需要跑，产物 page/vendor.js 已入库）：
//   1) npm i -D esbuild@0.28 --no-save
//   2) node tools/build_vendor.mjs
//
// 说明：这里故意用 npmmirror 之外的默认源，若无外网可先设
//   npm config set registry https://registry.npmmirror.com

import { build } from 'esbuild';
import { mkdir, writeFile, rm } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..');
const out = resolve(root, 'page/vendor.js');
const entry = resolve(root, '.vendor-entry.js');

const entrySource = `
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { gsap } from 'gsap';

window.THREE = THREE;
window.gsap = gsap;
window.THREE_ADDONS = { EffectComposer, RenderPass, UnrealBloomPass, OutputPass };
`;

await writeFile(entry, entrySource, 'utf8');

await build({
  entryPoints: [entry],
  bundle: true,
  format: 'iife',
  minify: true,
  target: ['es2020'],
  outfile: out,
  legalComments: 'none',
  logLevel: 'info',
});

await rm(entry, { force: true });
await mkdir(dirname(out), { recursive: true });
console.log('[vendor] 已生成', out);