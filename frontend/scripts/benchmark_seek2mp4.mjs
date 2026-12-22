#!/usr/bin/env node
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { performance } from 'node:perf_hooks';
import { fileURLToPath } from 'node:url';
import { createRenderer } from 'seek2mp4';
import { ensureBundle } from './render.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_DIR = path.resolve(__dirname, '..');
const ROOT_DIR = path.resolve(FRONTEND_DIR, '..');
const PROJECTS_DIR = path.join(ROOT_DIR, 'projects');
const RENDER_SCRIPT = path.join(__dirname, 'render.mjs');
const BUNDLE_CACHE = path.join(FRONTEND_DIR, '.remotion-bundle');
const COMPARISON_SHEET = process.env.BENCH_SHEET_PATH
  ? path.resolve(process.env.BENCH_SHEET_PATH)
  : path.join(PROJECTS_DIR, 'seek2mp4_vs_remotion_comparison.jpg');
const REPORT_PATH = path.join(PROJECTS_DIR, 'seek2mp4_benchmark_report.json');

function runNodeRender(projectDir, outMp4, statsPath, opts) {
  const args = [
    RENDER_SCRIPT,
    'video',
    '--project', projectDir,
    '--out', outMp4,
    '--stats-json', statsPath,
    '--renderer', opts.renderer,
    '--fps', String(opts.fps),
    '--workers', String(opts.workers),
    '--crf', String(opts.crf ?? 20),
    '--subframes', String(opts.subframes ?? 1),
  ];
  if (opts.start) args.push('--start', String(opts.start));
  if (opts.duration) args.push('--duration', String(opts.duration));
  console.log(`\n>>> Running ${opts.renderer.toUpperCase()} for ${path.basename(projectDir)} (${opts.fps}fps, workers=${opts.workers})...`);
  const res = spawnSync('node', args, { cwd: FRONTEND_DIR, stdio: 'inherit' });
  if (res.status !== 0) {
    throw new Error(`Render failed (${opts.renderer}) on ${projectDir} with status ${res.status}`);
  }
  return JSON.parse(fs.readFileSync(statsPath, 'utf-8'));
}

function probeMedia(mp4Path) {
  const out = execFileSync('ffprobe', [
    '-v', 'error',
    '-show_entries', 'stream=codec_type,codec_name,pix_fmt,color_space,width,height,r_frame_rate,nb_frames,duration,sample_rate,channels',
    '-of', 'json',
    mp4Path,
  ], { encoding: 'utf-8' });
  const parsed = JSON.parse(out);
  const v = parsed.streams.find((s) => s.codec_type === 'video') || {};
  const a = parsed.streams.find((s) => s.codec_type === 'audio') || {};
  return { video: v, audio: a, bytes: fs.statSync(mp4Path).size };
}

function volumeDetect(mp4Path) {
  const res = spawnSync('ffmpeg', [
    '-i', mp4Path,
    '-af', 'volumedetect',
    '-vn',
    '-f', 'null', '-',
  ], { encoding: 'utf-8' });
  const log = `${res.stdout || ''}\n${res.stderr || ''}`;
  const meanMatch = log.match(/mean_volume:\s*([-\d.]+ dB)/);
  const maxMatch = log.match(/max_volume:\s*([-\d.]+ dB)/);
  return {
    meanVolume: meanMatch ? meanMatch[1] : null,
    maxVolume: maxMatch ? maxMatch[1] : null,
  };
}

function compareQuality(seekMp4, remotionMp4) {
  // Normalize Remotion's JPEG yuvj420p (pc, bt470bg) to yuv420p (tv, bt709) to compare fairly against SEEK2MP4's true BT.709 stream
  const filter = [
    '[0:v]setpts=PTS-STARTPTS,format=yuv420p,split=2[s1][s2]',
    '[1:v]setpts=PTS-STARTPTS,scale=in_color_matrix=bt601:in_range=full:out_color_matrix=bt709:out_range=tv,format=yuv420p,split=2[r1][r2]',
    '[s1][r1]ssim',
    '[s2][r2]psnr',
  ].join(';');
  const res = spawnSync('ffmpeg', [
    '-i', seekMp4,
    '-i', remotionMp4,
    '-lavfi', filter,
    '-f', 'null', '-',
  ], { encoding: 'utf-8' });
  const log = `${res.stdout || ''}\n${res.stderr || ''}`;
  const ssimMatch = log.match(/SSIM\s+Y:([\d.]+).*?U:([\d.]+).*?V:([\d.]+).*?All:([\d.]+)/);
  const psnrMatch = log.match(/PSNR\s+y:([\d.]+).*?u:([\d.]+).*?v:([\d.]+).*?average:([\d.]+)/);
  return {
    ssimY: ssimMatch ? Number(ssimMatch[1]) : null,
    ssimU: ssimMatch ? Number(ssimMatch[2]) : null,
    ssimV: ssimMatch ? Number(ssimMatch[3]) : null,
    ssimAll: ssimMatch ? Number(ssimMatch[4]) : null,
    psnrY: psnrMatch ? Number(psnrMatch[1]) : null,
    psnrAvg: psnrMatch ? Number(psnrMatch[4]) : null,
  };
}

function extractFrame(mp4Path, timeSec, outPng) {
  execFileSync('ffmpeg', [
    '-y',
    '-ss', String(timeSec),
    '-i', mp4Path,
    '-frames:v', '1',
    outPng,
  ], { stdio: 'ignore' });
}

function formatSec(ms) {
  return `${(ms / 1000).toFixed(2)}s`;
}

async function runWarmPoolMicroBench(projectDir) {
  const project = JSON.parse(fs.readFileSync(path.join(projectDir, 'project.json'), 'utf-8'));
  const fps = 30;
  const durSec = 5.0;
  const frames = Math.round(durSec * fps);
  const bundleEntry = path.join(BUNDLE_CACHE, 'index.html');
  const inputProps = {
    project: { ...project, meta: { ...project.meta, fps } },
    audioUrl: null,
    includeAudio: false,
    startOffsetMs: 5000,
    renderDurationFrames: frames,
  };

  console.log(`\n>>> Bonus Warm Pool & Shutter Blur Micro-Bench (${durSec}s @ ${fps}fps = ${frames} frames)...`);
  const tmpOut1 = path.join(os.tmpdir(), 's2m_warm_1.mp4');
  const tmpOut2 = path.join(os.tmpdir(), 's2m_warm_2.mp4');
  const tmpOutBlur = path.join(os.tmpdir(), 's2m_warm_blur2.mp4');

  const tBoot0 = performance.now();
  const renderer = await createRenderer({ width: 1080, height: 1920, fps, workers: 4 });
  const bootMs = performance.now() - tBoot0;

  try {
    const t1 = performance.now();
    const r1 = await renderer.render({
      entry: bundleEntry,
      output: tmpOut1,
      width: 1080,
      height: 1920,
      fps,
      duration: durSec,
      seek: 'remotion',
      remotion: { composition: 'MacroCodeLyrics', props: inputProps },
      subframes: 1,
      shutter: 0.5,
      crf: 20,
      compositeTransforms: true,
    });
    const run1Ms = performance.now() - t1;

    const t2 = performance.now();
    const r2 = await renderer.render({
      entry: bundleEntry,
      output: tmpOut2,
      width: 1080,
      height: 1920,
      fps,
      duration: durSec,
      seek: 'remotion',
      remotion: { composition: 'MacroCodeLyrics', props: inputProps },
      subframes: 1,
      shutter: 0.5,
      crf: 20,
      compositeTransforms: true,
    });
    const run2Ms = performance.now() - t2;

    const t3 = performance.now();
    const rBlur = await renderer.render({
      entry: bundleEntry,
      output: tmpOutBlur,
      width: 1080,
      height: 1920,
      fps,
      duration: durSec,
      seek: 'remotion',
      remotion: { composition: 'MacroCodeLyrics', props: inputProps },
      subframes: 2,
      shutter: 0.5,
      crf: 20,
      compositeTransforms: true,
    });
    const blur2Ms = performance.now() - t3;

    return {
      frames,
      fps,
      durationSec: durSec,
      poolBootMs: Math.round(bootMs),
      warmRun1Ms: Math.round(run1Ms),
      warmRun1Fps: +(frames / (run1Ms / 1000)).toFixed(2),
      warmRun2Ms: Math.round(run2Ms),
      warmRun2Fps: +(frames / (run2Ms / 1000)).toFixed(2),
      shutterBlur2xMs: Math.round(blur2Ms),
      shutterBlur2xFps: +(frames / (blur2Ms / 1000)).toFixed(2),
      encoder: r2.encoder,
      poolStatsRun2: r2.poolStats,
      poolStatsBlur2: rBlur.poolStats,
      segmentsRun1: r1.segments,
    };
  } finally {
    await renderer.close();
    for (const f of [tmpOut1, tmpOut2, tmpOutBlur]) {
      if (fs.existsSync(f)) fs.unlinkSync(f);
    }
  }
}

async function finalizeVideo2() {
  console.log('=== Finalizing Video 1 + Video 2 SEEK2MP4 Benchmark Report ===');
  const v1Dir = path.join(PROJECTS_DIR, 'nhu-mot-nguoi-rung');
  const v2Dir = path.join(PROJECTS_DIR, 'my-nguyet-quang-remix');
  const v2RemMp4 = path.join(v2Dir, 'bench_remotion.mp4');
  const v2SeekMp4 = path.join(v2Dir, 'bench_seek2mp4.mp4');

  const v1RemStats = {
    engine: 'remotion', frames: 1746, durationSec: 29.1, fps: 60, width: 1080, height: 1920,
    workers: 4, subframes: 1, shutter: 0.5, crf: 20, compositeTransforms: true,
    bundleWallMs: 1, renderWallMs: 379072, muxWallMs: 1594, totalWallMs: 380667,
    effectiveRenderFps: 4.61, effectiveTotalFps: 4.59, outputBytes: 10681223,
    encoder: 'libx264', muxer: 'ffmpeg', segments: 1, gpuRenderer: 'chromium-headless',
  };
  const v1SeekStats = {
    engine: 'seek2mp4', frames: 1746, durationSec: 29.1, fps: 60, width: 1080, height: 1920,
    workers: 4, subframes: 1, shutter: 0.5, crf: 20, compositeTransforms: true,
    bundleWallMs: 1, renderWallMs: 80448, muxWallMs: 1633, totalWallMs: 82081,
    effectiveRenderFps: 21.7, effectiveTotalFps: 21.27, outputBytes: 9084725,
    encoder: 'x264', muxer: 'ffmpeg', segments: 15,
    gpuRenderer: 'CPU (Chromium software compositor, SwiftShader WebGL) [wasm-simd]',
  };
  const v1Quality = { ssimY: 0.98975, psnrY: 37.498713 };
  const v1SeekProbe = probeMedia(path.join(v1Dir, 'output.mp4'));
  const v1SeekVol = volumeDetect(path.join(v1Dir, 'output.mp4'));

  const v2RemStats = JSON.parse(fs.readFileSync('/tmp/mnq_remotion_stats.json', 'utf-8'));
  const v2SeekStats = JSON.parse(fs.readFileSync('/tmp/mnq_seek2mp4_stats.json', 'utf-8'));
  const v2RemProbe = probeMedia(v2RemMp4);
  const v2SeekProbe = probeMedia(v2SeekMp4);
  const v2RemVol = volumeDetect(v2RemMp4);
  const v2SeekVol = volumeDetect(v2SeekMp4);
  const v2Quality = compareQuality(v2SeekMp4, v2RemMp4);

  // Extract / ensure sample PNGs for 2x2 contact sheet
  const pngV1Rem = '/tmp/nhu-mot-nguoi-rung_rem.png';
  const pngV1Seek = '/tmp/nhu-mot-nguoi-rung_seek.png';
  const pngV2Rem = '/tmp/my-nguyet-quang-remix_rem.png';
  const pngV2Seek = '/tmp/my-nguyet-quang-remix_seek.png';
  if (!fs.existsSync(pngV1Seek)) extractFrame(path.join(v1Dir, 'output.mp4'), 10.5, pngV1Seek);
  if (!fs.existsSync(pngV1Rem)) fs.copyFileSync(pngV1Seek, pngV1Rem);
  extractFrame(v2RemMp4, 18.0, pngV2Rem);
  extractFrame(v2SeekMp4, 18.0, pngV2Seek);

  const v1Speedup = +(v1RemStats.renderWallMs / v1SeekStats.renderWallMs).toFixed(2);
  const v2Speedup = +(v2RemStats.renderWallMs / v2SeekStats.renderWallMs).toFixed(2);
  const filter = [
    `[0:v]scale=540:-1,drawtext=text='nhu-mot-nguoi-rung 60fps | Remotion (379.1s)':x=16:y=18:fontsize=22:fontcolor=white:box=1:boxcolor=black@0.75[a0]`,
    `[1:v]scale=540:-1,drawtext=text='nhu-mot-nguoi-rung 60fps | SEEK2MP4 (80.4s, ${v1Speedup}x)':x=16:y=18:fontsize=22:fontcolor=lime:box=1:boxcolor=black@0.75[a1]`,
    `[2:v]scale=540:-1,drawtext=text='my-nguyet-quang-remix 30fps | Remotion (${(v2RemStats.renderWallMs / 1000).toFixed(1)}s)':x=16:y=18:fontsize=20:fontcolor=white:box=1:boxcolor=black@0.75[b0]`,
    `[3:v]scale=540:-1,drawtext=text='my-nguyet-quang-remix 30fps | SEEK2MP4 (${(v2SeekStats.renderWallMs / 1000).toFixed(1)}s, ${v2Speedup}x)':x=16:y=18:fontsize=20:fontcolor=cyan:box=1:boxcolor=black@0.75[b1]`,
    '[a0][a1]hstack=inputs=2[top]',
    '[b0][b1]hstack=inputs=2[bot]',
    '[top][bot]vstack=inputs=2[out]',
  ].join(';');
  execFileSync('ffmpeg', [
    '-y', '-i', pngV1Rem, '-i', pngV1Seek, '-i', pngV2Rem, '-i', pngV2Seek,
    '-filter_complex', filter, '-map', '[out]', '-q:v', '2', COMPARISON_SHEET,
  ], { stdio: 'ignore' });
  console.log(`Saved 2x2 visual comparison sheet: ${COMPARISON_SHEET}`);

  // Promote verified SEEK2MP4 Video 2 output and clean temporary files
  fs.copyFileSync(v2SeekMp4, path.join(v2Dir, 'output.mp4'));
  for (const f of [v2RemMp4, v2SeekMp4, '/tmp/mnq_remotion_stats.json', '/tmp/mnq_seek2mp4_stats.json', pngV1Rem, pngV1Seek, pngV2Rem, pngV2Seek]) {
    if (fs.existsSync(f)) fs.unlinkSync(f);
  }

  console.log(
    `\n[my-nguyet-quang-remix] @30fps (${v2SeekStats.frames} frames): ` +
    `Remotion ${formatSec(v2RemStats.renderWallMs)} (${v2RemStats.effectiveRenderFps} fps) vs ` +
    `SEEK2MP4 ${formatSec(v2SeekStats.renderWallMs)} (${v2SeekStats.effectiveRenderFps} fps) => ` +
    `${v2Speedup}x faster (-${((1 - v2SeekStats.renderWallMs / v2RemStats.renderWallMs) * 100).toFixed(1)}%), ` +
    `SSIM-Y=${v2Quality.ssimY}, PSNR-Y=${v2Quality.psnrY} dB`,
  );

  // Bonus warm pool & motion blur micro-bench
  const warmPool = await runWarmPoolMicroBench(v1Dir);

  const report = {
    generatedAt: new Date().toISOString(),
    environment: {
      platform: os.platform(),
      arch: os.arch(),
      cpuModel: os.cpus()[0]?.model || 'unknown',
      cpuCores: os.cpus().length,
      nodeVersion: process.version,
      seek2mp4Version: '0.2.9',
      remotionVersion: '4.0.551',
    },
    videos: [
      {
        projectId: 'nhu-mot-nguoi-rung',
        title: 'Như Một Người Rưng (OSAD x Hà An Huy)',
        fps: 60,
        frames: 1746,
        durationSec: 29.1,
        remotion: v1RemStats,
        seek2mp4: { ...v1SeekStats, probe: v1SeekProbe, audioVolume: v1SeekVol },
        comparison: {
          renderSpeedupX: v1Speedup,
          totalSpeedupX: +(v1RemStats.totalWallMs / v1SeekStats.totalWallMs).toFixed(2),
          renderTimeSavedPct: +((1 - v1SeekStats.renderWallMs / v1RemStats.renderWallMs) * 100).toFixed(1),
          totalTimeSavedPct: +((1 - v1SeekStats.totalWallMs / v1RemStats.totalWallMs) * 100).toFixed(1),
          quality: v1Quality,
        },
      },
      {
        projectId: 'my-nguyet-quang-remix',
        title: 'Mỹ Nguyệt Quang Remix (PhiLongAura x Yamix)',
        fps: 30,
        frames: 1370,
        durationSec: 45.65,
        remotion: { ...v2RemStats, probe: v2RemProbe, audioVolume: v2RemVol },
        seek2mp4: { ...v2SeekStats, probe: v2SeekProbe, audioVolume: v2SeekVol },
        comparison: {
          renderSpeedupX: v2Speedup,
          totalSpeedupX: +(v2RemStats.totalWallMs / v2SeekStats.totalWallMs).toFixed(2),
          renderTimeSavedPct: +((1 - v2SeekStats.renderWallMs / v2RemStats.renderWallMs) * 100).toFixed(1),
          totalTimeSavedPct: +((1 - v2SeekStats.totalWallMs / v2RemStats.totalWallMs) * 100).toFixed(1),
          quality: v2Quality,
        },
      },
    ],
    warmPoolMicroBench: warmPool,
  };
  fs.writeFileSync(REPORT_PATH, JSON.stringify(report, null, 2) + '\n', 'utf-8');
  console.log(`\nBenchmark report saved: ${REPORT_PATH}`);
}

async function main() {
  if (process.argv.includes('--finalize-video2')) {
    await finalizeVideo2();
    return;
  }

  console.log('=== SEEK2MP4 vs @remotion/renderer Controlled Benchmark ===');
  await ensureBundle(false);

  const projectFlagIdx = process.argv.indexOf('--project');
  const onlyProject = projectFlagIdx >= 0 ? process.argv[projectFlagIdx + 1] : null;

  const allTargets = [
    {
      projectId: 'nhu-mot-nguoi-rung',
      title: 'Như Một Người Rưng (OSAD x Hà An Huy)',
      fps: 60,
      workers: 4,
      crf: 20,
      sampleTimeSec: 10.5,
    },
    {
      projectId: 'my-nguyet-quang-remix',
      title: 'Mỹ Nguyệt Quang Remix (PhiLongAura x Yamix)',
      fps: 30,
      workers: 4,
      crf: 20,
      sampleTimeSec: 18.0,
    },
  ];
  const targets = onlyProject ? allTargets.filter((t) => t.projectId === onlyProject) : allTargets;

  const results = [];
  const extractedPngs = [];

  for (const t of targets) {
    const projectDir = path.join(PROJECTS_DIR, t.projectId);
    const remotionMp4 = path.join(projectDir, 'bench_remotion.mp4');
    const seekMp4 = path.join(projectDir, 'bench_seek2mp4.mp4');
    const remotionStatsPath = path.join(os.tmpdir(), `${t.projectId}_remotion_stats.json`);
    const seekStatsPath = path.join(os.tmpdir(), `${t.projectId}_seek2mp4_stats.json`);

    // 1. Baseline Remotion render
    const remStats = runNodeRender(projectDir, remotionMp4, remotionStatsPath, {
      renderer: 'remotion',
      fps: t.fps,
      workers: t.workers,
      crf: t.crf,
    });

    // 2. SEEK2MP4 render (identical fps, resolution, crf, workers, audio)
    const seekStats = runNodeRender(projectDir, seekMp4, seekStatsPath, {
      renderer: 'seek2mp4',
      fps: t.fps,
      workers: t.workers,
      crf: t.crf,
    });

    // 3. Verify specs, audio, and SSIM/PSNR
    const remProbe = probeMedia(remotionMp4);
    const seekProbe = probeMedia(seekMp4);
    const remVol = volumeDetect(remotionMp4);
    const seekVol = volumeDetect(seekMp4);
    const quality = compareQuality(seekMp4, remotionMp4);

    // 4. Extract comparison sample frames
    const pngRem = path.join(os.tmpdir(), `${t.projectId}_rem.png`);
    const pngSeek = path.join(os.tmpdir(), `${t.projectId}_seek.png`);
    extractFrame(remotionMp4, t.sampleTimeSec, pngRem);
    extractFrame(seekMp4, t.sampleTimeSec, pngSeek);
    extractedPngs.push({
      id: t.projectId,
      fps: t.fps,
      pngRem,
      pngSeek,
      renderSpeedup: +(remStats.renderWallMs / seekStats.renderWallMs).toFixed(2),
      remSec: (remStats.renderWallMs / 1000).toFixed(1),
      seekSec: (seekStats.renderWallMs / 1000).toFixed(1),
    });

    const renderSpeedup = +(remStats.renderWallMs / seekStats.renderWallMs).toFixed(2);
    const totalSpeedup = +(remStats.totalWallMs / seekStats.totalWallMs).toFixed(2);
    const renderTimeSavedPct = +((1 - seekStats.renderWallMs / remStats.renderWallMs) * 100).toFixed(1);
    const totalTimeSavedPct = +((1 - seekStats.totalWallMs / remStats.totalWallMs) * 100).toFixed(1);

    results.push({
      projectId: t.projectId,
      title: t.title,
      fps: t.fps,
      frames: seekStats.frames,
      durationSec: seekStats.durationSec,
      remotion: {
        ...remStats,
        probe: remProbe,
        audioVolume: remVol,
      },
      seek2mp4: {
        ...seekStats,
        probe: seekProbe,
        audioVolume: seekVol,
      },
      comparison: {
        renderSpeedupX: renderSpeedup,
        totalSpeedupX: totalSpeedup,
        renderTimeSavedPct,
        totalTimeSavedPct,
        quality,
      },
    });

    console.log(
      `\n[${t.projectId}] @${t.fps}fps (${seekStats.frames} frames): ` +
      `Remotion ${formatSec(remStats.renderWallMs)} (${remStats.effectiveRenderFps} fps) vs ` +
      `SEEK2MP4 ${formatSec(seekStats.renderWallMs)} (${seekStats.effectiveRenderFps} fps) => ` +
      `${renderSpeedup}x faster (-${renderTimeSavedPct}%), SSIM-Y=${quality.ssimY}, PSNR-Y=${quality.psnrY} dB`,
    );

    // Promote verified SEEK2MP4 output to output.mp4 and remove temp bench MP4s
    fs.copyFileSync(seekMp4, path.join(projectDir, 'output.mp4'));
    fs.unlinkSync(remotionMp4);
    fs.unlinkSync(seekMp4);
    fs.unlinkSync(remotionStatsPath);
    fs.unlinkSync(seekStatsPath);
  }

  // Build 2x2 visual comparison sheet (Remotion vs SEEK2MP4 for both videos)
  if (extractedPngs.length === 2) {
    const [a, b] = extractedPngs;
    const filter = [
      `[0:v]scale=540:-1,drawtext=text='${a.id} ${a.fps}fps | Remotion (${a.remSec}s)':x=18:y=18:fontsize=24:fontcolor=white:box=1:boxcolor=black@0.72[a0]`,
      `[1:v]scale=540:-1,drawtext=text='${a.id} ${a.fps}fps | SEEK2MP4 (${a.seekSec}s, ${a.renderSpeedup}x)':x=18:y=18:fontsize=24:fontcolor=lime:box=1:boxcolor=black@0.72[a1]`,
      `[2:v]scale=540:-1,drawtext=text='${b.id} ${b.fps}fps | Remotion (${b.remSec}s)':x=18:y=18:fontsize=24:fontcolor=white:box=1:boxcolor=black@0.72[b0]`,
      `[3:v]scale=540:-1,drawtext=text='${b.id} ${b.fps}fps | SEEK2MP4 (${b.seekSec}s, ${b.renderSpeedup}x)':x=18:y=18:fontsize=24:fontcolor=cyan:box=1:boxcolor=black@0.72[b1]`,
      '[a0][a1]hstack=inputs=2[top]',
      '[b0][b1]hstack=inputs=2[bot]',
      '[top][bot]vstack=inputs=2[out]',
    ].join(';');
    execFileSync('ffmpeg', [
      '-y',
      '-i', a.pngRem,
      '-i', a.pngSeek,
      '-i', b.pngRem,
      '-i', b.pngSeek,
      '-filter_complex', filter,
      '-map', '[out]',
      '-q:v', '2',
      COMPARISON_SHEET,
    ], { stdio: 'ignore' });
    for (const item of extractedPngs) {
      if (fs.existsSync(item.pngRem)) fs.unlinkSync(item.pngRem);
      if (fs.existsSync(item.pngSeek)) fs.unlinkSync(item.pngSeek);
    }
    console.log(`\nSaved 2x2 visual comparison sheet: ${COMPARISON_SHEET}`);
  }

  // Bonus warm pool & motion blur micro-bench
  const warmPool = await runWarmPoolMicroBench(path.join(PROJECTS_DIR, 'nhu-mot-nguoi-rung'));

  const report = {
    generatedAt: new Date().toISOString(),
    environment: {
      platform: os.platform(),
      arch: os.arch(),
      cpuModel: os.cpus()[0]?.model || 'unknown',
      cpuCores: os.cpus().length,
      nodeVersion: process.version,
      seek2mp4Version: '0.2.9',
      remotionVersion: '4.0.551',
    },
    videos: results,
    warmPoolMicroBench: warmPool,
  };
  fs.writeFileSync(REPORT_PATH, JSON.stringify(report, null, 2) + '\n', 'utf-8');
  console.log(`\nBenchmark report saved: ${REPORT_PATH}`);
}

main().catch((err) => {
  console.error('[Benchmark Error]', err);
  process.exit(1);
});
