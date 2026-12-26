#!/usr/bin/env node
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { performance } from 'node:perf_hooks';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { bundle } from '@remotion/bundler';
import { renderMedia, renderStill, selectComposition } from '@remotion/renderer';
import { render as seekRender } from 'seek2mp4';
import { checkSetup, packageVersion, setupStatePath } from '../node_modules/seek2mp4/dist/setup.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_DIR = path.resolve(__dirname, '..');
const ENTRY_POINT = path.join(FRONTEND_DIR, 'src', 'remotion', 'index.ts');
const BUNDLE_CACHE = path.join(FRONTEND_DIR, '.remotion-bundle');

function parseArgs(argv) {
  const args = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const key = a.slice(2);
      const val = argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[++i] : true;
      args[key] = val;
    } else {
      args._.push(a);
    }
  }
  return args;
}

function getLatestMtime(dir) {
  let latest = 0;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      latest = Math.max(latest, getLatestMtime(full));
    } else {
      latest = Math.max(latest, fs.statSync(full).mtimeMs);
    }
  }
  return latest;
}

export function getSeek2Mp4Status() {
  const stPath = setupStatePath();
  let setup = null;
  if (fs.existsSync(stPath)) {
    try {
      setup = JSON.parse(fs.readFileSync(stPath, 'utf-8'));
    } catch {
      setup = null;
    }
  }
  try {
    checkSetup({ gpu: false });
    return {
      installed: true,
      ready: true,
      version: packageVersion(),
      statePath: stPath,
      setup,
      error: null,
    };
  } catch (err) {
    return {
      installed: true,
      ready: false,
      version: packageVersion(),
      statePath: stPath,
      setup,
      error: err instanceof Error ? err.message : String(err),
    };
  }
}

export async function ensureBundle(forceRebuild = false) {
  const stampFile = path.join(BUNDLE_CACHE, '.source_mtime');
  const srcMtime = getLatestMtime(path.join(FRONTEND_DIR, 'src', 'remotion'));
  const typesMtime = fs.statSync(path.join(FRONTEND_DIR, 'src', 'types.ts')).mtimeMs;
  const maxMtime = Math.max(srcMtime, typesMtime);

  if (!forceRebuild && fs.existsSync(stampFile)) {
    const saved = Number(fs.readFileSync(stampFile, 'utf-8').trim());
    if (saved >= maxMtime && fs.existsSync(path.join(BUNDLE_CACHE, 'index.html'))) {
      const pubEng = path.join(FRONTEND_DIR, 'public', 'jizura_engine.js');
      const bdlEng = path.join(BUNDLE_CACHE, 'jizura_engine.js');
      if (fs.existsSync(pubEng) && (!fs.existsSync(bdlEng) || fs.statSync(pubEng).mtimeMs > fs.statSync(bdlEng).mtimeMs)) {
        fs.copyFileSync(pubEng, bdlEng);
      }
      const pubFonts = path.join(FRONTEND_DIR, 'public', 'fonts');
      const bdlFonts = path.join(BUNDLE_CACHE, 'fonts');
      if (fs.existsSync(pubFonts)) {
        fs.mkdirSync(bdlFonts, { recursive: true });
        for (const fn of fs.readdirSync(pubFonts)) {
          const srcF = path.join(pubFonts, fn);
          const dstF = path.join(bdlFonts, fn);
          if (!fs.existsSync(dstF) || fs.statSync(srcF).mtimeMs > fs.statSync(dstF).mtimeMs) {
            fs.copyFileSync(srcF, dstF);
          }
        }
      }
      return BUNDLE_CACHE;
    }
  }

  console.log('[Remotion] Bundling composition...');
  const serveUrl = await bundle({
    entryPoint: ENTRY_POINT,
    outDir: BUNDLE_CACHE,
    onProgress: (p) => {
      if (p === 100) console.log('[Remotion] Bundle complete.');
    },
  });
  const pubEng = path.join(FRONTEND_DIR, 'public', 'jizura_engine.js');
  if (fs.existsSync(pubEng)) {
    fs.copyFileSync(pubEng, path.join(BUNDLE_CACHE, 'jizura_engine.js'));
  }
  const pubFonts = path.join(FRONTEND_DIR, 'public', 'fonts');
  const bdlFonts = path.join(BUNDLE_CACHE, 'fonts');
  if (fs.existsSync(pubFonts)) {
    fs.mkdirSync(bdlFonts, { recursive: true });
    for (const fn of fs.readdirSync(pubFonts)) {
      fs.copyFileSync(path.join(pubFonts, fn), path.join(bdlFonts, fn));
    }
  }
  fs.writeFileSync(stampFile, String(maxMtime));
  return serveUrl;
}

function findFfmpeg() {
  const candidates = [];
  if (process.env.LCS_FFMPEG_BIN) candidates.push(process.env.LCS_FFMPEG_BIN);
  const rootDir = path.resolve(FRONTEND_DIR, '..');
  const exe = process.platform === 'win32' ? 'ffmpeg.exe' : 'ffmpeg';
  candidates.push(
    path.join(rootDir, 'runtime', 'ffmpeg', exe),
    path.join(rootDir, 'runtime', 'ffmpeg', 'bin', exe),
  );
  for (const p of candidates) {
    if (p && fs.existsSync(p)) return p;
  }
  return 'ffmpeg';
}

function findChrome() {
  const candidates = [
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  ];
  if (process.env.LOCALAPPDATA) {
    candidates.push(path.join(process.env.LOCALAPPDATA, 'Google', 'Chrome', 'Application', 'chrome.exe'));
    candidates.push(path.join(process.env.LOCALAPPDATA, 'Microsoft', 'Edge', 'Application', 'msedge.exe'));
  }
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  return undefined;
}

function applyProjectOverrides(project, args) {
  if (args.preset) project.meta.preset = String(args.preset);
  if (args.fps) project.meta.fps = Number(args.fps);
  if (args.aspect) {
    const a = String(args.aspect);
    project.meta.aspect = a;
    const base = 1080;
    const even = (n) => Math.max(64, Math.round(n / 2) * 2);
    if (a === '16:9') {
      project.meta.width = 1920;
      project.meta.height = 1080;
    } else if (a === '1:1') {
      project.meta.width = 1080;
      project.meta.height = 1080;
    } else if (a === '4:3') {
      project.meta.width = even(base * 4 / 3);
      project.meta.height = base;
    } else if (a === '3:4') {
      project.meta.width = base;
      project.meta.height = even(base * 4 / 3);
    } else if (a === '4:5') {
      project.meta.width = base;
      project.meta.height = even(base * 5 / 4);
    } else if (a === '21:9') {
      project.meta.width = even(base * 21 / 9);
      project.meta.height = base;
    } else {
      project.meta.width = 1080;
      project.meta.height = 1920;
    }
  }
}

const VIDEO_FX_PRESETS = {
  'neon-ktv': { brightness: 0.045, contrast: 1.08, saturation: 1.22, gamma: 1.16, bloomOpacity: 0.22, bloomSigma: 14, vignetteAngle: 'PI/5', rgbShift: 0, grain: 0 },
  'cinematic-mv': { brightness: 0.015, contrast: 1.14, saturation: 1.08, gamma: 1.05, bloomOpacity: 0.14, bloomSigma: 16, vignetteAngle: 'PI/4.5', rgbShift: 0, grain: 2 },
  'dreamy-glow': { brightness: 0.04, contrast: 1.02, saturation: 1.10, gamma: 1.12, bloomOpacity: 0.30, bloomSigma: 20, vignetteAngle: 'PI/5.5', rgbShift: 0, grain: 3 },
  'cyber-club': { brightness: 0.02, contrast: 1.18, saturation: 1.30, gamma: 1.08, bloomOpacity: 0.20, bloomSigma: 12, vignetteAngle: 'PI/4.5', rgbShift: 3, grain: 0 },
  'natural-clean': { brightness: 0.015, contrast: 1.03, saturation: 1.03, gamma: 1.05, bloomOpacity: 0, bloomSigma: 0, vignetteAngle: 'PI/6', rgbShift: 0, grain: 0 },
};

function clamp01(val, fallback) {
  const n = Number(val);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(0, Math.min(1, n));
}

function buildAudioPolishFilter(mode) {
  const m = String(mode || 'off').toLowerCase();
  if (m === 'live-karaoke') {
    return 'highpass=f=55,equalizer=f=220:t=q:w=1.2:g=-1.8,equalizer=f=3200:t=q:w=1.1:g=2.2,acompressor=threshold=-18dB:ratio=2.8:attack=12:release=160:makeup=2.5dB,alimiter=limit=0.93:level=false';
  }
  if (m === 'studio-loudness') {
    return 'highpass=f=40,acompressor=threshold=-16dB:ratio=2.2:attack=15:release=180:makeup=1.8dB,alimiter=limit=0.95:level=false';
  }
  return '';
}

function buildVideoFxFiltergraph({ width, height, fps, presetId, beatZoom, beatFlash, beats, startSec, durSec, extraGrain }) {
  const p = VIDEO_FX_PRESETS[presetId] || VIDEO_FX_PRESETS['neon-ktv'];
  const bpm = Math.max(55, Math.min(200, Number(beats?.bpm || 120)));
  const period = 60 / bpm;
  const firstBeatSec = Array.isArray(beats?.beatsMs) && beats.beatsMs.length ? Math.max(0, Number(beats.beatsMs[0]) / 1000 - startSec) : 0;
  const phase = ((firstBeatSec % period) + period) % period;

  const selectedDrops = [];
  if (Array.isArray(beats?.dropMs)) {
    const sorted = beats.dropMs
      .map((ms) => Number(ms) / 1000 - startSec)
      .filter((t) => Number.isFinite(t) && t >= 0.05 && t <= durSec - 0.05)
      .sort((a, b) => a - b);
    for (const t of sorted) {
      if (!selectedDrops.length || t - selectedDrops[selectedDrops.length - 1] >= 2.2) {
        selectedDrops.push(t);
      }
      if (selectedDrops.length >= 10) break;
    }
  }
  const dropSum = selectedDrops.length ? selectedDrops.map((t) => `exp(-9.5*abs(t-${t.toFixed(2)}))`).join('+') : '0';
  const pulse = `pow(0.5+0.5*cos(2*PI*(t-${phase.toFixed(3)})/${period.toFixed(4)}),4)`;

  const zoomAmp = clamp01(beatZoom, 0.45);
  const flashAmp = clamp01(beatFlash, 0.35);
  const zoomExpr = zoomAmp > 0.005
    ? `1+${(0.032 * zoomAmp).toFixed(4)}*${pulse}+${(0.048 * zoomAmp).toFixed(4)}*min(1,${dropSum})`
    : '1';
  const flashExpr = flashAmp > 0.005
    ? (selectedDrops.length
      ? `${(0.085 * flashAmp).toFixed(4)}*min(1,${dropSum})`
      : `${(0.024 * flashAmp).toFixed(4)}*${pulse}`)
    : '0';

  const basePrefix = `[0:v]scale=${width}:${height}:force_original_aspect_ratio=increase:flags=bicubic,crop=${width}:${height}`;
  const preFpsTail = [];
  if (p.rgbShift > 0) preFpsTail.push(`rgbashift=rh=${p.rgbShift}:bh=-${p.rgbShift}`);
  preFpsTail.push(`vignette=angle=${p.vignetteAngle}`);
  preFpsTail.push(`fps=${fps}`);

  const postFps = [];
  const zoomFilters = [];
  if (zoomAmp > 0.01) {
    zoomFilters.push(`scale=w='trunc(${width}*(${zoomExpr})/4)*4':h='trunc(${height}*(${zoomExpr})/4)*4':eval=frame:flags=fast_bilinear`);
    zoomFilters.push(`crop=${width}:${height}:'(iw-${width})/2':'(ih-${height})/2'`);
    postFps.push(...zoomFilters);
  }
  const brightExpr = flashExpr !== '0' ? `${p.brightness.toFixed(4)}+${flashExpr}` : p.brightness.toFixed(4);
  const evalPart = flashExpr !== '0' ? ':eval=frame' : '';
  postFps.push(`eq=brightness='${brightExpr}':contrast=${p.contrast.toFixed(3)}:saturation=${p.saturation.toFixed(3)}:gamma=${p.gamma.toFixed(3)}${evalPart}`);

  const grainAmt = Math.max(p.grain || 0, extraGrain ? 4 : 0);
  if (grainAmt > 0) postFps.push(`noise=c0s=${grainAmt}:c0f=t`);
  postFps.push('format=rgba');

  const tailStr = [...preFpsTail, ...postFps].join(',');
  const zoomChain = zoomFilters.join(',');
  if (p.bloomOpacity > 0.005) {
    const qSigma = Math.max(0.5, p.bloomSigma / 4).toFixed(2);
    return {
      graph: `${basePrefix},split=2[bg_base][bg_hi];[bg_hi]scale=trunc(iw/8)*2:trunc(ih/8)*2:flags=fast_bilinear,eq=brightness=-0.24:contrast=1.48,gblur=sigma=${qSigma},scale=${width}:${height}:flags=bilinear[bg_bloom];[bg_base][bg_bloom]blend=all_mode=screen:all_opacity=${p.bloomOpacity.toFixed(3)},${tailStr}[bg_fx]`,
      zoomChain,
    };
  }
  return { graph: `${basePrefix},${tailStr}[bg_fx]`, zoomChain };
}

function writeJizuraSeekRunner(projectDir, jizuraProject, beats, startSec, overlayOpts = null) {
  const engineUrl = pathToFileURL(path.join(FRONTEND_DIR, 'public', 'jizura_engine.js')).href;
  const safeJson = (obj) => JSON.stringify(obj).replace(/<\//g, '<\\/');
  const overlayEnabled = Boolean(overlayOpts && overlayOpts.enabled);
  const ovCfg = overlayEnabled
    ? {
        enabled: true,
        width: Number(overlayOpts.width || 1080),
        height: Number(overlayOpts.height || 1920),
        overlayGlow: clamp01(overlayOpts.overlayGlow, 0.75),
        scrimAmount: clamp01(overlayOpts.scrimAmount, 0.40),
        layoutZone: String(overlayOpts.layoutZone || 'center-free-tb'),
      }
    : { enabled: false };

  const html = `<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<title>JIZURA Deterministic SEEK2MP4 Runner</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;900&family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet">
<style>
  html, body { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; background: #000; }
  canvas { display: block; width: 100%; height: 100%; }
</style>
<script src="${engineUrl}"></script>
</head>
<body>
<canvas id="cv"></canvas>
<script>
(() => {
  const JIZURA_PROJECT = ${safeJson(jizuraProject)};
  const BEATS = ${safeJson(beats || {})};
  const START_SEC = ${Number(startSec || 0)};
  const OVERLAY = ${safeJson(ovCfg)};
  const HUD_CHARS = '0123456789:./-_()【】・No.LYRICRECUNTITLEDXYlinebpminterlude—─／ ';

  function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  if (OVERLAY.enabled) {
    JIZURA_PROJECT.keyBg = 'off';
    const OPAQUE_PLATE_LAYOUTS = ['subtitleBar', 'splitScreen', 'shoji', 'shadowPlay', 'wall', 'panels'];
    JIZURA_PROJECT.enabled = Object.assign({}, JIZURA_PROJECT.enabled || {});
    JIZURA_PROJECT.enabled.layout = Object.assign({}, JIZURA_PROJECT.enabled.layout || {});
    for (const k of OPAQUE_PLATE_LAYOUTS) JIZURA_PROJECT.enabled.layout[k] = false;
    JIZURA_PROJECT.enabled.trans = Object.assign({}, JIZURA_PROJECT.enabled.trans || {});
    if (window.J && typeof window.J.order === 'function') {
      for (const k of window.J.order('trans')) JIZURA_PROJECT.enabled.trans[k] = false;
    }
    if (OVERLAY.layoutZone === 'center-free-tb') {
      JIZURA_PROJECT.centerFree = true;
      JIZURA_PROJECT.centerDir = 'tb';
    } else if (OVERLAY.layoutZone === 'center-free-lr') {
      JIZURA_PROJECT.centerFree = true;
      JIZURA_PROJECT.centerDir = 'lr';
    } else {
      JIZURA_PROJECT.centerFree = false;
    }
  }

  const seed = Number(JIZURA_PROJECT.seed || 123456789);
  const origRandom = Math.random;
  Math.random = mulberry32(seed);
  const renderer = new window.J.Renderer();
  Math.random = origRandom;

  const studio = JIZURA_PROJECT._studioMeta || {};
  const beatsSec = Array.isArray(studio.beatsSec)
    ? studio.beatsSec
    : Array.isArray(BEATS.beatsMs)
      ? BEATS.beatsMs.map((ms) => ms / 1000)
      : [];
  const rawEnergy = Array.isArray(studio.energy)
    ? studio.energy
    : Array.isArray(BEATS.bassEnvelope)
      ? BEATS.bassEnvelope.map((v) => Math.max(0, Math.min(1, v / 100)))
      : [];
  const audioLike = (beatsSec.length || rawEnergy.length || studio.bpm || BEATS.bpm)
    ? {
        name: 'master_audio.wav',
        duration: Number(studio.durationSec || 0) || (beatsSec.length ? beatsSec[beatsSec.length - 1] + 2 : 30),
        bpm: Number(studio.bpm || BEATS.bpm || 120),
        beats: beatsSec,
        energy: new Float32Array(rawEnergy),
        energyRate: Number(studio.energyRate || BEATS.fps || 30),
      }
    : null;

  const plan = window.J.plan(JIZURA_PROJECT, audioLike);
  if (OVERLAY.enabled && plan && Array.isArray(plan.cuts)) {
    for (const c of plan.cuts) c.trans = null;
  }
  if (OVERLAY.enabled && plan && plan.style && Array.isArray(plan.style.schemes)) {
    const lumFn = window.J.lum || (() => 1);
    plan.style.schemes = plan.style.schemes.map((sc) => {
      const o = Object.assign({}, sc);
      if (lumFn(o.fg || '#FFFFFF') < 0.62) {
        o.fg = '#FFFFFF';
        o.sub = '#E5EDFF';
      }
      if (lumFn(o.sub || '#E5EDFF') < 0.45) {
        o.sub = '#E5EDFF';
      }
      if (lumFn(o.ink || '#FFFFFF') < 0.30) {
        o.ink = (lumFn(o.accent || '#FF3D9A') > 0.25 ? o.accent : '#FFFFFF');
      }
      if (lumFn(o.accent || '#39F2C8') < 0.22) {
        o.accent = lumFn(o.accent2 || '#39F2C8') > 0.28 ? o.accent2 : '#39F2C8';
      }
      if (lumFn(o.ghostA || '#FF3D9A') < 0.22) o.ghostA = '#FF3D9A';
      if (lumFn(o.ghostB || '#39F2C8') < 0.22) o.ghostB = '#39F2C8';
      return o;
    });
  }

  const cv = document.getElementById('cv');
  const ctx = cv.getContext('2d', { alpha: false });

  let fgCv = null, fgCtx = null, s1Cv = null, s1Ctx = null, s2Cv = null, s2Ctx = null, compCv = null, compCtx = null;
  let scrimTopCv = null, scrimBotCv = null;
  let s1w = 180, s1h = 320, s2w = 72, s2h = 128, scrimH = 538;
  if (OVERLAY.enabled) {
    const W = OVERLAY.width, H = OVERLAY.height;
    s1w = Math.max(64, Math.round(W / 6));
    s1h = Math.max(64, Math.round(H / 6));
    s2w = Math.max(32, Math.round(W / 15));
    s2h = Math.max(32, Math.round(H / 15));
    scrimH = Math.max(16, Math.round(H * 0.28));
    const mk = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; };
    fgCv = mk(W, H); fgCtx = fgCv.getContext('2d', { alpha: true });
    s1Cv = mk(s1w, s1h); s1Ctx = s1Cv.getContext('2d', { alpha: true });
    s2Cv = mk(s2w, s2h); s2Ctx = s2Cv.getContext('2d', { alpha: true });
    compCv = mk(W, H); compCtx = compCv.getContext('2d', { alpha: true });

    // Pre-bake feathered top/bottom glass scrim strips once (zero per-frame gradient allocations)
    if (OVERLAY.scrimAmount > 0.01) {
      const topA = (0.50 * OVERLAY.scrimAmount).toFixed(3);
      const botA = (0.56 * OVERLAY.scrimAmount).toFixed(3);
      scrimTopCv = mk(16, scrimH);
      const stCtx = scrimTopCv.getContext('2d', { alpha: true });
      const gTop = stCtx.createLinearGradient(0, 0, 0, scrimH);
      gTop.addColorStop(0, 'rgba(4,6,14,' + topA + ')');
      gTop.addColorStop(1, 'rgba(4,6,14,0)');
      stCtx.fillStyle = gTop;
      stCtx.fillRect(0, 0, 16, scrimH);

      scrimBotCv = mk(16, scrimH);
      const sbCtx = scrimBotCv.getContext('2d', { alpha: true });
      const gBot = sbCtx.createLinearGradient(0, 0, 0, scrimH);
      gBot.addColorStop(0, 'rgba(4,6,14,0)');
      gBot.addColorStop(1, 'rgba(4,6,14,' + botA + ')');
      sbCtx.fillStyle = gBot;
      sbCtx.fillRect(0, 0, 16, scrimH);
    }
  }

  window.ready = false;
  window.seek = (t) => {
    const absT = Math.max(0, START_SEC + Number(t || 0));
    if (!OVERLAY.enabled) {
      const w = document.documentElement.clientWidth || plan.W;
      const h = document.documentElement.clientHeight || plan.H;
      if (cv.width !== w || cv.height !== h) {
        cv.width = w;
        cv.height = h;
      }
      const scale = cv.width / Math.max(1, plan.W);
      renderer.frame(ctx, plan, absT, { scale });
      return;
    }

    const W = OVERLAY.width, H = OVERLAY.height;
    if (cv.width !== W * 2 || cv.height !== H) {
      cv.width = W * 2;
      cv.height = H;
    }
    const scale = W / Math.max(1, plan.W);
    fgCtx.setTransform(1, 0, 0, 1, 0, 0);
    fgCtx.globalCompositeOperation = 'source-over';
    fgCtx.globalAlpha = 1;
    fgCtx.filter = 'none';
    fgCtx.clearRect(0, 0, W, H);
    renderer.frame(fgCtx, plan, absT, { scale, transparent: true, noTrans: true });

    compCtx.setTransform(1, 0, 0, 1, 0, 0);
    compCtx.globalCompositeOperation = 'source-over';
    compCtx.globalAlpha = 1;
    compCtx.clearRect(0, 0, W, H);

    // 1. Pre-baked feathered top/bottom glass scrim keeping center singer face zone clear
    if (scrimTopCv && scrimBotCv) {
      compCtx.drawImage(scrimTopCv, 0, 0, W, scrimH);
      compCtx.drawImage(scrimBotCv, 0, H - scrimH, W, scrimH);
    }

    // 2. Fast pyramid downscale copies (zero slow software Skia blur convolutions)
    s1Ctx.setTransform(1, 0, 0, 1, 0, 0);
    s1Ctx.globalAlpha = 1;
    s1Ctx.globalCompositeOperation = 'copy';
    s1Ctx.drawImage(fgCv, 0, 0, s1w, s1h);

    if (OVERLAY.overlayGlow > 0.02) {
      s2Ctx.setTransform(1, 0, 0, 1, 0, 0);
      s2Ctx.globalAlpha = 1;
      s2Ctx.globalCompositeOperation = 'copy';
      s2Ctx.drawImage(s1Cv, 0, 0, s2w, s2h);

      const cut = window.J.cutAt ? window.J.cutAt(plan, absT) : null;
      const schemes = (plan && plan.style && plan.style.schemes) || [];
      const sc = schemes.length ? schemes[(cut ? (cut.scheme || 0) : 0) % schemes.length] : {};
      const accent = (sc && (sc.accent || sc.ghostA)) || '#FF3D9A';
      s2Ctx.globalCompositeOperation = 'source-in';
      s2Ctx.fillStyle = accent;
      s2Ctx.fillRect(0, 0, s2w, s2h);

      compCtx.globalAlpha = Math.min(0.88, OVERLAY.overlayGlow * 0.78);
      compCtx.drawImage(s2Cv, 0, 0, W, H);
    }

    // 3. Soft readability drop-shadow from 1/6 pyramid level
    s1Ctx.globalCompositeOperation = 'source-in';
    s1Ctx.fillStyle = '#000000';
    s1Ctx.fillRect(0, 0, s1w, s1h);
    compCtx.globalAlpha = 0.88;
    compCtx.drawImage(s1Cv, 0, Math.round(H * 0.003), W, H);

    // 4. Crisp full-resolution foreground typography & effects
    compCtx.globalAlpha = 1;
    compCtx.globalCompositeOperation = 'source-over';
    compCtx.drawImage(fgCv, 0, 0);

    // 5. Pack side-by-side without extra alphaCv: [0..W] Premultiplied RGB | [W..2W] 8-bit Alpha Matte
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
    ctx.fillStyle = '#000000';
    ctx.fillRect(0, 0, W * 2, H);
    ctx.drawImage(compCv, 0, 0);

    compCtx.globalCompositeOperation = 'source-in';
    compCtx.fillStyle = '#FFFFFF';
    compCtx.fillRect(0, 0, W, H);
    ctx.drawImage(compCv, W, 0);
  };

  (async () => {
    try {
      const txt = String(JIZURA_PROJECT.lyrics || '') + String(JIZURA_PROJECT.title || '') + String(JIZURA_PROJECT.artist || '') + HUD_CHARS;
      if (window.J.ensureFonts) {
        const keys = window.J.fontsOfPlan ? window.J.fontsOfPlan(plan) : undefined;
        await window.J.ensureFonts(txt, keys);
      }
      if (document.fonts && document.fonts.ready) {
        await document.fonts.ready;
      }
    } catch (e) {
      // fallback fonts
    } finally {
      window.seek(0);
      window.ready = true;
    }
  })();
})();
</script>
</body>
</html>
`;
  const runnerPath = path.join(projectDir, '.seek_jizura_runner.html');
  fs.writeFileSync(runnerPath, html, 'utf-8');
  return runnerPath;
}

function buildFxOverride(args) {
  const fxConfigOverride = {};
  if (args.mood) fxConfigOverride.mood = String(args.mood);
  if (args.seed !== undefined) fxConfigOverride.seed = Number(args.seed);
  if (args['camera-mode']) fxConfigOverride.cameraMode = String(args['camera-mode']);
  if (args.entrance) fxConfigOverride.entranceMode = String(args.entrance);
  if (args['lyric-stage']) fxConfigOverride.lyricStageMode = String(args['lyric-stage']);
  if (args['no-line-numbers']) fxConfigOverride.showLineNumbers = false;
  if (args['no-interlude-bar']) fxConfigOverride.showInterludeBar = false;
  if (args['no-reflection']) fxConfigOverride.showReflection = false;
  if (args.mascot) fxConfigOverride.mascot = true;
  if (args['lyric-pill']) fxConfigOverride.lyricPill = true;
  if (args.grain) fxConfigOverride.filmGrain = true;
  if (args['no-grain']) fxConfigOverride.filmGrain = false;
  if (args['bg-video']) fxConfigOverride.bgVideo = true;
  if (args['no-bg-video']) fxConfigOverride.bgVideo = false;
  if (args['video-fx-preset']) fxConfigOverride.videoFxPreset = String(args['video-fx-preset']);
  if (args['beat-zoom'] !== undefined) fxConfigOverride.beatZoom = clamp01(args['beat-zoom'], 0.45);
  if (args['beat-flash'] !== undefined) fxConfigOverride.beatFlash = clamp01(args['beat-flash'], 0.35);
  if (args.scrim !== undefined) fxConfigOverride.scrimAmount = clamp01(args.scrim, 0.40);
  if (args['overlay-glow'] !== undefined) fxConfigOverride.overlayGlow = clamp01(args['overlay-glow'], 0.75);
  if (args['layout-zone']) fxConfigOverride.layoutZone = String(args['layout-zone']);
  if (args['audio-polish']) fxConfigOverride.audioPolish = String(args['audio-polish']);
  return fxConfigOverride;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const mode = args._[0] || 'video'; // 'video' | 'still' | 'status' | 'bundle'
  const ffmpegBin = findFfmpeg();

  if (mode === 'status') {
    console.log(JSON.stringify(getSeek2Mp4Status(), null, 2));
    return;
  }

  if (mode === 'bundle') {
    const outDir = await ensureBundle(Boolean(args.rebuild));
    console.log(`[Remotion] Bundle ready: ${outDir}`);
    return;
  }

  const projectDir = path.resolve(String(args.project || args._[1] || ''));
  if (!projectDir || !fs.existsSync(path.join(projectDir, 'project.json'))) {
    throw new Error(`project.json not found in ${projectDir}`);
  }

  const project = JSON.parse(fs.readFileSync(path.join(projectDir, 'project.json'), 'utf-8'));
  applyProjectOverrides(project, args);

  const startSec = Number(args.start || 0);
  const fullDurSec = project.meta.durationMs / 1000;
  const durSec = args.duration ? Math.min(Number(args.duration), fullDurSec - startSec) : fullDurSec - startSec;
  if (durSec <= 0.1) throw new Error(`Invalid duration (${durSec}s)`);

  const targetFps = Number(project.meta.fps || 30);
  const targetWidth = args['out-width'] ? Math.max(64, Math.round(Number(args['out-width']) / 2) * 2) : Number(project.meta.width || 1080);
  const targetHeight = args['out-height'] ? Math.max(64, Math.round(Number(args['out-height']) / 2) * 2) : Number(project.meta.height || 1920);
  const scale = args.scale ? Number(args.scale) : 1;
  const totalFrames = Math.max(1, Math.round(durSec * targetFps));
  const crf = Number(args.crf || 20);
  const workers = Math.max(1, Math.min(8, Number(args.workers || args.concurrency || Math.min(4, os.cpus().length || 4))));
  const subframes = Math.max(1, Number(args.subframes || 1));
  const rawShutter = args.shutter !== undefined ? Number(args.shutter) : 0.5;
  const shutter = rawShutter > 1 ? Math.min(1, rawShutter / 360) : Math.max(0.01, Math.min(1, rawShutter));
  const compositeTransforms = !Boolean(args['no-composite-transforms']);

  const fxConfigOverride = buildFxOverride(args);
  const visualMode = String(args['visual-mode'] || project.meta?.fxConfig?.visualMode || 'code3d').toLowerCase();
  if (!['jizura', 'code3d', 'hybrid'].includes(visualMode)) {
    throw new Error(`Unsupported --visual-mode "${visualMode}". Use jizura, code3d, or hybrid.`);
  }
  fxConfigOverride.visualMode = visualMode;

  const baseFxCfg = project.meta?.fxConfig || {};
  const overlayPackOnly = Boolean(args['overlay-pack']);
  const silentOnly = Boolean(args['silent-only']);
  const wantBgVideo = !silentOnly && Boolean(fxConfigOverride.bgVideo ?? baseFxCfg.bgVideo ?? false);
  const sourceVideoPath = args['source-video']
    ? path.resolve(String(args['source-video']))
    : path.join(projectDir, project.meta?.sourceVideoFile || 'source_video.mp4');
  const useBgVideo = wantBgVideo && fs.existsSync(sourceVideoPath);
  const videoFxCfg = {
    presetId: String(fxConfigOverride.videoFxPreset || baseFxCfg.videoFxPreset || 'neon-ktv'),
    beatZoom: clamp01(fxConfigOverride.beatZoom ?? baseFxCfg.beatZoom, 0.45),
    beatFlash: clamp01(fxConfigOverride.beatFlash ?? baseFxCfg.beatFlash, 0.35),
    scrimAmount: clamp01(fxConfigOverride.scrimAmount ?? baseFxCfg.scrimAmount, 0.40),
    overlayGlow: clamp01(fxConfigOverride.overlayGlow ?? baseFxCfg.overlayGlow, 0.75),
    layoutZone: String(fxConfigOverride.layoutZone || baseFxCfg.layoutZone || 'center-free-tb'),
    audioPolish: String(fxConfigOverride.audioPolish || baseFxCfg.audioPolish || (useBgVideo ? 'live-karaoke' : 'off')),
  };

  let jizuraProject = null;
  const jzPath = path.join(projectDir, 'jizura_project.json');
  if (fs.existsSync(jzPath)) {
    try {
      jizuraProject = JSON.parse(fs.readFileSync(jzPath, 'utf-8'));
      if (args.aspect) jizuraProject.aspect = String(args.aspect);
      if (args.fps) jizuraProject.fps = Number(args.fps);
    } catch {
      jizuraProject = null;
    }
  }

  let backdropUrl = null;
  const backdropRel = String(project.meta?.backdropFile || '').trim();
  const backdropCands = [
    ...(backdropRel ? [path.join(projectDir, backdropRel)] : []),
    path.join(projectDir, 'backdrop_art.jpg'),
    path.join(projectDir, 'backdrop_art.png'),
  ];
  for (const bc of backdropCands) {
    if (fs.existsSync(bc)) {
      const mime = bc.toLowerCase().endsWith('.png') ? 'image/png' : 'image/jpeg';
      backdropUrl = `data:${mime};base64,${fs.readFileSync(bc).toString('base64')}`;
      break;
    }
  }

  const effectivePreset = String(args.preset || project.meta?.preset || 'macro-3d-vscode');
  const codeOverlayPackMode = (useBgVideo || overlayPackOnly) && visualMode !== 'jizura' && effectivePreset !== 'neon-water-remix';
  const startOffsetMs = Math.round(startSec * 1000);
  const inputProps = {
    project,
    audioUrl: null,
    includeAudio: false,
    startOffsetMs,
    presetOverride: args.preset ? String(args.preset) : undefined,
    fxConfigOverride: Object.keys(fxConfigOverride).length ? fxConfigOverride : undefined,
    renderDurationFrames: totalFrames,
    visualMode,
    jizuraProject,
    transparentBg: codeOverlayPackMode,
    overlayAlphaPack: codeOverlayPackMode,
    backdropUrl,
  };

  const tBundle0 = performance.now();
  const serveUrl = await ensureBundle(Boolean(args.rebuild));
  const bundleWallMs = performance.now() - tBundle0;

  if (mode === 'still') {
    const browserExecutable = findChrome();
    const chromiumOptions = {
      disableWebSecurity: true,
      headless: true,
      args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
    };
    const composition = await selectComposition({
      serveUrl,
      id: 'MacroCodeLyrics',
      inputProps,
      browserExecutable,
      chromiumOptions,
    });
    const timeSec = Number(args.time || 0);
    const frame = Math.max(0, Math.min(composition.durationInFrames - 1, Math.round(timeSec * composition.fps)));
    const outPng = path.resolve(String(args.out || path.join(projectDir, `still_${timeSec.toFixed(1)}s.png`)));
    fs.mkdirSync(path.dirname(outPng), { recursive: true });
    console.log(`[Remotion] Rendering still at t=${timeSec}s (frame ${frame}) -> ${outPng}`);
    await renderStill({
      composition,
      serveUrl,
      output: outPng,
      frame,
      inputProps,
      imageFormat: 'png',
      browserExecutable,
      chromiumOptions,
    });
    console.log(`[Remotion] Still saved: ${outPng}`);
    return;
  }

  // Decide rendering engine ('seek2mp4' vs 'remotion')
  const requestedRenderer = String(args.renderer || 'auto').toLowerCase();
  if (!['auto', 'seek2mp4', 'remotion'].includes(requestedRenderer)) {
    throw new Error(`Unsupported --renderer "${requestedRenderer}". Use auto, seek2mp4, or remotion.`);
  }

  let chosenRenderer = 'remotion';
  if (requestedRenderer === 'seek2mp4') {
    checkSetup({ gpu: false });
    chosenRenderer = 'seek2mp4';
  } else if (requestedRenderer === 'auto') {
    const st = getSeek2Mp4Status();
    if (st.ready && scale === 1) {
      chosenRenderer = 'seek2mp4';
    } else {
      if (!st.ready) {
        console.log(`[Renderer] seek2mp4 not ready (${st.error || 'setup required'}), falling back to @remotion/renderer.`);
      }
      chosenRenderer = 'remotion';
    }
  }

  // Auto-use /dev/shm RAM disk for temporary seek2mp4/Chromium files when >= 2.5 GiB free on Linux
  let shmScratchDir = null;
  if (process.platform === 'linux' && fs.existsSync('/dev/shm')) {
    try {
      const st = fs.statfsSync('/dev/shm');
      const freeBytes = Number(st.bavail) * Number(st.bsize);
      if (freeBytes >= 2.5 * 1024 * 1024 * 1024) {
        const uid = typeof process.getuid === 'function' ? process.getuid() : 0;
        shmScratchDir = path.join('/dev/shm', `lcs-scratch-${uid}`);
        fs.mkdirSync(shmScratchDir, { recursive: true });
        process.env.TMPDIR = shmScratchDir;
      }
    } catch {
      shmScratchDir = null;
    }
  }

  const outMp4 = path.resolve(String(args.out || path.join(projectDir, 'output.mp4')));
  const silentBaseDir = shmScratchDir || path.dirname(outMp4);
  const silentMp4 = path.join(silentBaseDir, `.silent_${path.basename(outMp4)}_${process.pid}.mp4`);
  const reuseSilentPath = args['reuse-silent'] ? path.resolve(String(args['reuse-silent'])) : null;
  const reusingSilent = Boolean(reuseSilentPath && fs.existsSync(reuseSilentPath));
  if (reuseSilentPath && !reusingSilent) {
    throw new Error(`--reuse-silent file not found: ${reuseSilentPath}`);
  }
  const activeSilentMp4 = reusingSilent ? reuseSilentPath : silentMp4;
  fs.mkdirSync(path.dirname(outMp4), { recursive: true });

  const tRender0 = performance.now();
  let seekRes = null;

  const jizuraOverlayMode = (useBgVideo || overlayPackOnly) && visualMode === 'jizura' && Boolean(jizuraProject);

  if (reusingSilent) {
    console.log(`[Renderer] Reusing pre-rendered silent overlay: ${activeSilentMp4}`);
  } else if (chosenRenderer === 'seek2mp4') {
    const exactDurationSec = totalFrames / targetFps;
    if (visualMode === 'jizura' && jizuraProject) {
      const overlayOpts = jizuraOverlayMode
        ? {
            enabled: true,
            width: targetWidth,
            height: targetHeight,
            overlayGlow: videoFxCfg.overlayGlow,
            scrimAmount: videoFxCfg.scrimAmount,
            layoutZone: videoFxCfg.layoutZone,
          }
        : null;
      const runnerPath = writeJizuraSeekRunner(projectDir, jizuraProject, project.beats, startSec, overlayOpts);
      const renderW = jizuraOverlayMode ? targetWidth * 2 : targetWidth;
      const renderCrf = jizuraOverlayMode ? Math.min(crf, 18) : crf;
      console.log(
        `[SEEK2MP4] Rendering JIZURA Canvas2D${jizuraOverlayMode ? ' RGBA-OVERLAY' : ''} ${totalFrames} frames (${exactDurationSec.toFixed(2)}s @ ${targetFps}fps, ${renderW}x${targetHeight}, workers=${workers}, subframes=${subframes}, crf=${renderCrf}, shm=${Boolean(shmScratchDir)})...`,
      );
      let lastLoggedPct = -10;
      seekRes = await seekRender({
        entry: runnerPath,
        output: silentMp4,
        width: renderW,
        height: targetHeight,
        fps: targetFps,
        duration: exactDurationSec,
        seek: 'custom',
        workers,
        segmentSeconds: 'auto',
        subframes,
        shutter,
        preset: jizuraOverlayMode ? 'fast' : 'balanced',
        crf: renderCrf,
        ...(ffmpegBin !== 'ffmpeg' ? { ffmpegPath: ffmpegBin } : {}),
        onProgress: (done, total) => {
          const pct = Math.min(100, Math.round((done / Math.max(1, total)) * 100));
          if (pct >= lastLoggedPct + 10 || pct === 100) {
            console.log(`[SEEK2MP4] Progress: ${pct}%`);
            lastLoggedPct = pct;
          }
        },
      });
    } else {
      // SECURITY: Only pass our locally built Remotion bundle entry to seek2mp4.
      const bundleEntry = path.join(BUNDLE_CACHE, 'index.html');
      const renderW = codeOverlayPackMode ? targetWidth * 2 : targetWidth;
      const renderCrf = codeOverlayPackMode ? Math.min(crf, 18) : crf;
      const renderPreset = codeOverlayPackMode ? 'fast' : 'balanced';
      const useCompositeTransforms = (visualMode === 'hybrid' || codeOverlayPackMode || effectivePreset === 'neon-water-remix') ? false : compositeTransforms;
      console.log(
        `[SEEK2MP4] Rendering ${visualMode.toUpperCase()}${codeOverlayPackMode ? ' RGBA-DUALBG-OVERLAY' : ''} ${totalFrames} frames (${exactDurationSec.toFixed(2)}s @ ${targetFps}fps, ${renderW}x${targetHeight}, preset=${project.meta.preset}, workers=${workers}, subframes=${subframes}, compositeTransforms=${useCompositeTransforms}, crf=${renderCrf}, shm=${Boolean(shmScratchDir)})...`,
      );
      let lastLoggedPct = -10;
      seekRes = await seekRender({
        entry: bundleEntry,
        output: silentMp4,
        width: renderW,
        height: targetHeight,
        fps: targetFps,
        duration: exactDurationSec,
        seek: 'remotion',
        remotion: {
          composition: 'MacroCodeLyrics',
          props: inputProps,
        },
        workers,
        segmentSeconds: 'auto',
        subframes,
        shutter,
        preset: renderPreset,
        crf: renderCrf,
        compositeTransforms: useCompositeTransforms,
        ...(ffmpegBin !== 'ffmpeg' ? { ffmpegPath: ffmpegBin } : {}),
        onProgress: (done, total) => {
          const pct = Math.min(100, Math.round((done / Math.max(1, total)) * 100));
          if (pct >= lastLoggedPct + 10 || pct === 100) {
            console.log(`[SEEK2MP4] Progress: ${pct}%`);
            lastLoggedPct = pct;
          }
        },
      });
    }
  } else {
    const browserExecutable = findChrome();
    const chromiumOptions = {
      disableWebSecurity: true,
      headless: true,
      args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
    };
    const composition = await selectComposition({
      serveUrl,
      id: 'MacroCodeLyrics',
      inputProps,
      browserExecutable,
      chromiumOptions,
    });
    const overrideComp = {
      ...composition,
      durationInFrames: totalFrames,
    };
    console.log(
      `[Remotion] Rendering ${totalFrames} frames (${durSec.toFixed(2)}s @ ${overrideComp.fps}fps, ${overrideComp.width}x${overrideComp.height}, scale=${scale}, preset=${project.meta.preset}, concurrency=${workers}, crf=${crf})...`,
    );
    let lastLoggedPct = -10;
    await renderMedia({
      composition: overrideComp,
      serveUrl,
      codec: 'h264',
      pixelFormat: 'yuv420p',
      x264Preset: 'veryfast',
      crf,
      scale,
      imageFormat: 'jpeg',
      jpegQuality: 90,
      muted: true,
      concurrency: workers,
      outputLocation: silentMp4,
      inputProps,
      browserExecutable,
      chromiumOptions,
      onProgress: ({ progress }) => {
        const pct = Math.round(progress * 100);
        if (pct >= lastLoggedPct + 10 || pct === 100) {
          console.log(`[Remotion] Progress: ${pct}%`);
          lastLoggedPct = pct;
        }
      },
    });
  }

  const renderWallMs = performance.now() - tRender0;

  // Mux master_audio.wav (+ optional source_video Footage FX composite, foley_mix.wav & film grain)
  const masterWav = path.join(projectDir, project.meta.audioFile || 'master_audio.wav');
  const foleyPath = args.foley ? path.resolve(String(args.foley)) : null;
  const hasFoley = Boolean(foleyPath && fs.existsSync(foleyPath));
  const wantGrain = args.grain
    ? true
    : args['no-grain']
      ? false
      : Boolean(fxConfigOverride.filmGrain ?? project.meta?.fxConfig?.filmGrain ?? false);
  const audioPolishFilter = buildAudioPolishFilter(videoFxCfg.audioPolish);

  const tMux0 = performance.now();
  if (silentOnly) {
    console.log(`[Renderer] Silent-only mode: saving ${activeSilentMp4} -> ${outMp4}`);
    if (reusingSilent) {
      fs.copyFileSync(activeSilentMp4, outMp4);
    } else {
      try {
        fs.renameSync(silentMp4, outMp4);
      } catch (err) {
        if (err && err.code === 'EXDEV') {
          fs.copyFileSync(silentMp4, outMp4);
          fs.unlinkSync(silentMp4);
        } else {
          throw err;
        }
      }
    }
  } else if (useBgVideo) {
    const fgMaskPath = args['fg-mask']
      ? path.resolve(String(args['fg-mask']))
      : path.join(projectDir, project.meta?.foregroundMaskFile || 'foreground_mask.png');
    const useFgMask = fs.existsSync(fgMaskPath) && (fxConfigOverride.textBehindSubject ?? baseFxCfg.textBehindSubject ?? true) !== false;
    console.log(
      `[FFmpeg] Compositing ${visualMode.toUpperCase()}${codeOverlayPackMode ? ' RGBA-DUALBG' : ''}${useFgMask ? ' +2.5D-FG-MASK' : ''} overlay onto source video (${videoFxCfg.presetId}, zone=${videoFxCfg.layoutZone}, zoom=${videoFxCfg.beatZoom}, flash=${videoFxCfg.beatFlash}, audioPolish=${videoFxCfg.audioPolish}) -> ${outMp4}`,
    );
    const hasAudioFile = fs.existsSync(masterWav);
    const ffArgs = [
      '-y',
      '-ss', String(startSec),
      '-t', String(durSec.toFixed(3)),
      '-i', sourceVideoPath,
      '-i', activeSilentMp4,
    ];
    let nextInputIdx = 2;
    let audioIdx = -1;
    let foleyIdx = -1;
    let maskIdx = -1;
    if (hasAudioFile) {
      audioIdx = nextInputIdx++;
      ffArgs.push('-ss', String(startSec), '-t', String(durSec.toFixed(3)), '-i', masterWav);
    }
    if (hasFoley) {
      foleyIdx = nextInputIdx++;
      ffArgs.push('-ss', String(startSec), '-t', String(durSec.toFixed(3)), '-i', foleyPath);
    }
    if (useFgMask) {
      maskIdx = nextInputIdx++;
      ffArgs.push('-loop', '1', '-t', String(durSec.toFixed(3)), '-i', fgMaskPath);
    }

    const { graph: bgGraph, zoomChain } = buildVideoFxFiltergraph({
      width: targetWidth,
      height: targetHeight,
      fps: targetFps,
      presetId: videoFxCfg.presetId,
      beatZoom: videoFxCfg.beatZoom,
      beatFlash: videoFxCfg.beatFlash,
      beats: project.beats,
      startSec,
      durSec,
      extraGrain: wantGrain,
    });
    const fadeOutSt = Math.max(0, durSec - 1.10).toFixed(3);
    let fgExtractGraph = '';
    if (jizuraOverlayMode) {
      fgExtractGraph = `[1:v]fps=${targetFps},split=2[ov_l][ov_r];[ov_l]crop=${targetWidth}:${targetHeight}:0:0,format=rgba[fg_rgb];[ov_r]crop=${targetWidth}:${targetHeight}:${targetWidth}:0,format=gray[fg_a];[fg_rgb][fg_a]alphamerge[fg_rgba]`;
    } else if (codeOverlayPackMode) {
      fgExtractGraph = `[1:v]fps=${targetFps},split=2[ov_b][ov_w];[ov_b]crop=${targetWidth}:${targetHeight}:0:0,format=gbrp,lutrgb=r='if(lt(val,3),0,val)':g='if(lt(val,3),0,val)':b='if(lt(val,3),0,val)',split=2[b_rgb][b_ref];[ov_w]crop=${targetWidth}:${targetHeight}:${targetWidth}:0,format=gbrp[w_ref];[w_ref][b_ref]blend=all_mode=difference,negate,format=gray,lut=y='if(lt(val,4),0,if(gt(val,252),255,val))'[fg_a];[b_rgb]format=rgba[fg_rgb];[fg_rgb][fg_a]alphamerge[fg_rgba]`;
    } else {
      fgExtractGraph = `[1:v]fps=${targetFps},scale=${targetWidth}:${targetHeight},format=rgba[fg_sc]`;
    }

    let videoComp = '';
    if (jizuraOverlayMode || codeOverlayPackMode) {
      if (useFgMask && maskIdx >= 0) {
        const matteZoom = zoomChain ? `,${zoomChain}` : '';
        videoComp = `${bgGraph};${fgExtractGraph};[bg_fx]split=2[bg_under][bg_fg_src];[bg_under][fg_rgba]overlay=0:0:format=rgb:alpha=premultiplied[mid_comp];[${maskIdx}:v]scale=${targetWidth}:${targetHeight}:flags=bicubic,fps=${targetFps}${matteZoom},format=gray[fg_matte];[bg_fg_src]format=rgba[fg_src_rgba];[fg_src_rgba][fg_matte]alphamerge[fg_cutout];[mid_comp][fg_cutout]overlay=0:0:format=rgb,fade=t=in:st=0:d=0.30,fade=t=out:st=${fadeOutSt}:d=1.10,format=yuv420p[vout]`;
      } else {
        videoComp = `${bgGraph};${fgExtractGraph};[bg_fx][fg_rgba]overlay=0:0:format=rgb:alpha=premultiplied,fade=t=in:st=0:d=0.30,fade=t=out:st=${fadeOutSt}:d=1.10,format=yuv420p[vout]`;
      }
    } else {
      videoComp = `${bgGraph};${fgExtractGraph};[bg_fx][fg_sc]blend=all_mode=screen:all_opacity=0.95,fade=t=in:st=0:d=0.30,fade=t=out:st=${fadeOutSt}:d=1.10,format=yuv420p[vout]`;
    }

    const filters = [videoComp];
    const afOutSt = Math.max(0, durSec - 1.20).toFixed(3);
    const afTail = `afade=t=in:st=0:d=0.22,afade=t=out:st=${afOutSt}:d=1.20`;
    const polishPart = audioPolishFilter ? `${audioPolishFilter},` : '';
    if (audioIdx >= 0 && foleyIdx >= 0) {
      filters.push(`[${audioIdx}:a][${foleyIdx}:a]amix=inputs=2:duration=first:weights=1 0.28:normalize=0,${polishPart}${afTail}[aout]`);
    } else if (audioIdx >= 0) {
      filters.push(`[${audioIdx}:a]aformat=sample_rates=48000:channel_layouts=stereo,${polishPart}${afTail}[aout]`);
    }

    ffArgs.push(
      '-filter_complex', filters.join(';'),
      '-map', '[vout]',
    );
    if (audioIdx >= 0) {
      ffArgs.push('-map', '[aout]', '-c:a', 'aac', '-b:a', '256k', '-ar', '48000', '-ac', '2');
    } else {
      ffArgs.push('-an');
    }
    ffArgs.push(
      '-map_metadata', '-1',
      '-c:v', 'libx264',
      '-preset', 'veryfast',
      '-crf', String(args.crf ? Number(args.crf) : 21),
      '-maxrate', '6500k',
      '-bufsize', '13000k',
      '-pix_fmt', 'yuv420p',
      '-movflags', '+faststart',
      '-shortest',
      outMp4,
    );
    execFileSync(ffmpegBin, ffArgs, { stdio: 'inherit' });
    if (!reusingSilent) fs.unlinkSync(silentMp4);
  } else if (fs.existsSync(masterWav)) {
    console.log(`[FFmpeg] Muxing master audio (${startSec}s + ${durSec.toFixed(2)}s, foley=${hasFoley}, grain=${wantGrain}) -> ${outMp4}`);
    const ffArgs = [
      '-y',
      '-i', activeSilentMp4,
      '-ss', String(startSec),
      '-t', String(durSec.toFixed(3)),
      '-i', masterWav,
    ];
    if (hasFoley) {
      ffArgs.push('-ss', String(startSec), '-t', String(durSec.toFixed(3)), '-i', foleyPath);
    }
    if (wantGrain) {
      ffArgs.push('-vf', 'noise=c0s=4:c0f=t', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', String(crf), '-pix_fmt', 'yuv420p');
    } else {
      ffArgs.push('-c:v', 'copy');
    }
    if (hasFoley) {
      const fStr = audioPolishFilter
        ? `[1:a][2:a]amix=inputs=2:duration=first:weights=1 0.28:normalize=0,${audioPolishFilter}[aout]`
        : '[1:a][2:a]amix=inputs=2:duration=first:weights=1 0.28:normalize=0[aout]';
      ffArgs.push('-filter_complex', fStr, '-map', '0:v:0', '-map', '[aout]');
    } else if (audioPolishFilter) {
      ffArgs.push('-af', audioPolishFilter, '-map', '0:v:0', '-map', '1:a:0');
    } else {
      ffArgs.push('-map', '0:v:0', '-map', '1:a:0');
    }
    ffArgs.push(
      '-c:a', 'aac',
      '-b:a', '256k',
      '-ar', '48000',
      '-ac', '2',
      '-movflags', '+faststart',
      '-shortest',
      outMp4,
    );
    execFileSync(ffmpegBin, ffArgs, { stdio: 'inherit' });
    if (!reusingSilent) fs.unlinkSync(silentMp4);
  } else if (reusingSilent) {
    fs.copyFileSync(activeSilentMp4, outMp4);
  } else {
    try {
      fs.renameSync(silentMp4, outMp4);
    } catch (err) {
      if (err && err.code === 'EXDEV') {
        fs.copyFileSync(silentMp4, outMp4);
        fs.unlinkSync(silentMp4);
      } else {
        throw err;
      }
    }
  }
  const muxWallMs = performance.now() - tMux0;
  const totalWallMs = bundleWallMs + renderWallMs + muxWallMs;
  const effectiveRenderFps = +(totalFrames / Math.max(0.001, renderWallMs / 1000)).toFixed(2);
  const effectiveTotalFps = +(totalFrames / Math.max(0.001, totalWallMs / 1000)).toFixed(2);

  const statsSummary = {
    engine: chosenRenderer,
    frames: totalFrames,
    durationSec: +durSec.toFixed(3),
    fps: targetFps,
    width: targetWidth,
    height: targetHeight,
    workers,
    subframes,
    shutter,
    crf,
    compositeTransforms,
    bundleWallMs: Math.round(bundleWallMs),
    renderWallMs: Math.round(renderWallMs),
    muxWallMs: Math.round(muxWallMs),
    totalWallMs: Math.round(totalWallMs),
    effectiveRenderFps,
    effectiveTotalFps,
    outputBytes: fs.statSync(outMp4).size,
    encoder: seekRes?.encoder || 'libx264',
    muxer: seekRes?.muxer || 'ffmpeg',
    segments: seekRes?.segments || 1,
    gpuRenderer: seekRes?.gpuRenderer || 'chromium-headless',
    poolStats: seekRes?.poolStats || null,
    warnings: seekRes?.warnings || [],
  };

  console.log(
    `[RENDER_STATS] ${JSON.stringify({
      ...statsSummary,
      poolStats: undefined,
      warnings: undefined,
    })}`,
  );

  if (args['stats-json']) {
    const statsPath = path.resolve(String(args['stats-json']));
    fs.mkdirSync(path.dirname(statsPath), { recursive: true });
    fs.writeFileSync(
      statsPath,
      JSON.stringify(
        {
          ...statsSummary,
          segmentStats: seekRes?.segmentStats || null,
        },
        null,
        2,
      ) + '\n',
      'utf-8',
    );
  }

  console.log(`[Done] Final video saved via ${chosenRenderer.toUpperCase()} in ${(totalWallMs / 1000).toFixed(2)}s (${effectiveRenderFps} render fps): ${outMp4}`);
}

const isDirectRun = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isDirectRun) {
  main().catch((err) => {
    console.error('[Render Error]', err);
    process.exit(1);
  });
}
