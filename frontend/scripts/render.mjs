#!/usr/bin/env node
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { performance } from 'node:perf_hooks';
import { fileURLToPath } from 'node:url';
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
    project.meta.aspect = String(args.aspect);
    if (args.aspect === '16:9') {
      project.meta.width = 1920;
      project.meta.height = 1080;
    } else if (args.aspect === '1:1') {
      project.meta.width = 1080;
      project.meta.height = 1080;
    } else {
      project.meta.width = 1080;
      project.meta.height = 1920;
    }
  }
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
  const targetWidth = Number(project.meta.width || 1080);
  const targetHeight = Number(project.meta.height || 1920);
  const scale = args.scale ? Number(args.scale) : 1;
  const totalFrames = Math.max(1, Math.round(durSec * targetFps));
  const crf = Number(args.crf || 20);
  const workers = Math.max(1, Math.min(8, Number(args.workers || args.concurrency || Math.min(4, os.cpus().length || 4))));
  const subframes = Math.max(1, Number(args.subframes || 1));
  const rawShutter = args.shutter !== undefined ? Number(args.shutter) : 0.5;
  const shutter = rawShutter > 1 ? Math.min(1, rawShutter / 360) : Math.max(0.01, Math.min(1, rawShutter));
  const compositeTransforms = !Boolean(args['no-composite-transforms']);

  const fxConfigOverride = buildFxOverride(args);
  const startOffsetMs = Math.round(startSec * 1000);
  const inputProps = {
    project,
    audioUrl: null,
    includeAudio: false,
    startOffsetMs,
    presetOverride: args.preset ? String(args.preset) : undefined,
    fxConfigOverride: Object.keys(fxConfigOverride).length ? fxConfigOverride : undefined,
    renderDurationFrames: totalFrames,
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

  const outMp4 = path.resolve(String(args.out || path.join(projectDir, 'output.mp4')));
  const silentMp4 = path.join(path.dirname(outMp4), `.silent_${path.basename(outMp4)}`);
  fs.mkdirSync(path.dirname(outMp4), { recursive: true });

  const tRender0 = performance.now();
  let seekRes = null;

  if (chosenRenderer === 'seek2mp4') {
    // SECURITY: Only pass our locally built Remotion bundle entry to seek2mp4.
    const bundleEntry = path.join(BUNDLE_CACHE, 'index.html');
    const exactDurationSec = totalFrames / targetFps;
    console.log(
      `[SEEK2MP4] Rendering ${totalFrames} frames (${exactDurationSec.toFixed(2)}s @ ${targetFps}fps, ${targetWidth}x${targetHeight}, preset=${project.meta.preset}, workers=${workers}, subframes=${subframes}, compositeTransforms=${compositeTransforms}, crf=${crf})...`,
    );
    let lastLoggedPct = -10;
    seekRes = await seekRender({
      entry: bundleEntry,
      output: silentMp4,
      width: targetWidth,
      height: targetHeight,
      fps: targetFps,
      duration: exactDurationSec,
      seek: 'remotion',
      remotion: {
        composition: 'MacroCodeLyrics',
        props: inputProps,
      },
      workers,
      subframes,
      shutter,
      crf,
      compositeTransforms,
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

  // Mux master_audio.wav (+ optional foley_mix.wav & FFmpeg film grain)
  const masterWav = path.join(projectDir, project.meta.audioFile || 'master_audio.wav');
  const foleyPath = args.foley ? path.resolve(String(args.foley)) : null;
  const hasFoley = Boolean(foleyPath && fs.existsSync(foleyPath));
  const wantGrain = args.grain
    ? true
    : args['no-grain']
      ? false
      : Boolean(fxConfigOverride.filmGrain ?? project.meta?.fxConfig?.filmGrain ?? false);

  const tMux0 = performance.now();
  if (fs.existsSync(masterWav)) {
    console.log(`[FFmpeg] Muxing master audio (${startSec}s + ${durSec.toFixed(2)}s, foley=${hasFoley}, grain=${wantGrain}) -> ${outMp4}`);
    const ffArgs = [
      '-y',
      '-i', silentMp4,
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
      ffArgs.push(
        '-filter_complex', '[1:a][2:a]amix=inputs=2:duration=first:weights=1 0.28:normalize=0[aout]',
        '-map', '0:v:0',
        '-map', '[aout]',
      );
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
    fs.unlinkSync(silentMp4);
  } else {
    fs.renameSync(silentMp4, outMp4);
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
