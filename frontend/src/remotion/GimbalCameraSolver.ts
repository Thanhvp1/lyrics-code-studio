import type { CameraModeId, CodeLine, InterludeSpan, LineChoreography } from '../types';

export interface GimbalSample {
  camX: number;
  camY: number;
  rotX: number;
  rotY: number;
  rotZ: number;
  scale: number;
  offX: number;
  offY: number;
  skewX: number;
}

export interface GimbalTrack {
  sampleStepMs: number;
  count: number;
  camX: Float32Array;
  camY: Float32Array;
  rotX: Float32Array;
  rotY: Float32Array;
  rotZ: Float32Array;
  scale: Float32Array;
  offX: Float32Array;
  offY: Float32Array;
  skewX: Float32Array;
}

const BASE_POSE = {
  rotX: 13.8,
  rotY: -3.2,
  rotZ: 4.2,
  scale: 1.0,
  offX: 0,
  offY: 0,
  skewX: 0,
};

function clamp01(v: number): number {
  return v <= 0 ? 0 : v >= 1 ? 1 : v;
}

function easeOutQuad(t: number): number {
  const k = clamp01(t);
  return 1 - (1 - k) * (1 - k);
}

function easeInOutCubic(t: number): number {
  const k = clamp01(t);
  return k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
}

/** Smooth C-infinity soft-hinge approximating max(0, u) with zero corner jerk. */
export function softExcess(u: number, knee = 140): number {
  if (u > 12 * knee) return u;
  if (u < -12 * knee) return 0;
  return knee * Math.log1p(Math.exp(u / knee));
}

/**
 * Exact analytical update for a critically-damped harmonic oscillator (zeta = 1.0).
 * Guaranteed unconditionally stable with zero overshoot and continuous C1 velocity.
 */
export function stepCriticallyDamped(
  pos: number,
  vel: number,
  target: number,
  omega: number,
  dt: number,
): [number, number] {
  const e = Math.exp(-omega * dt);
  const d = pos - target;
  const c = vel + omega * d;
  const nextPos = target + (d + c * dt) * e;
  const nextVel = (vel - c * omega * dt) * e;
  return [nextPos, nextVel];
}

/**
 * Continuous floating-point character typing progress in [0, rawCode.length].
 * Smoothly interpolates across timestamps and rapid clusters so neither the caret
 * nor the camera receives discrete +43px staircase impulses.
 */
export function getContinuousCharProgress(line: CodeLine | undefined, timeMs: number): number {
  if (!line) return 0;
  const ts = line.charTimestampsMs;
  const n = line.rawCode.length;
  if (!ts || ts.length === 0 || n === 0) return 0;
  const m = Math.min(n, ts.length);
  if (timeMs < ts[0]) return 0;
  if (timeMs >= ts[m - 1] + 65) return n;

  // Binary search: find largest index with ts[idx] <= timeMs
  let lo = 0;
  let hi = m - 1;
  let ans = 0;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (ts[mid] <= timeMs) {
      ans = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }

  // Expand to cluster [i0 .. j) sharing the same timestamp
  let i0 = ans;
  while (i0 > 0 && ts[i0 - 1] === ts[ans]) i0--;
  let j = ans + 1;
  while (j < m && ts[j] === ts[ans]) j++;

  const t0 = ts[i0];
  const t1 = j < m ? Math.max(t0 + 32, ts[j]) : t0 + 65;
  const frac = easeOutQuad(clamp01((timeMs - t0) / (t1 - t0)));
  const count = i0 + (j - i0) * frac;
  return Math.min(n, Math.max(0, count));
}

export function getActiveLineIndexSmooth(lines: CodeLine[], timeMs: number): number {
  if (lines.length === 0) return 0;
  let active = 0;
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].startMs <= timeMs + 35) active = i;
    else break;
  }
  return active;
}

function findActiveInterlude(interludes: InterludeSpan[], timeMs: number): InterludeSpan | null {
  for (const sp of interludes) {
    if (timeMs >= sp.startMs && timeMs <= sp.endMs) return sp;
  }
  return null;
}

function computeTargetPose(
  mode: CameraModeId,
  tSec: number,
  line: CodeLine | undefined,
  choreo: LineChoreography | undefined,
  timeMs: number,
  bpm: number,
): { rotX: number; rotY: number; rotZ: number; scale: number; offX: number; offY: number; skewX: number; omegaRot: number; omegaScale: number } {
  const kind = line?.kind || 'statement';
  const role = choreo?.role || (kind === 'error' ? 'kime' : kind === 'control' ? 'branch' : kind === 'declaration' || kind === 'closer' ? 'intro' : 'narrative');
  const beatLenSec = 60 / Math.max(60, bpm || 120);
  const beat2Phase = (tSec / (beatLenSec * 2)) * Math.PI * 2;
  const beatBreath = 0.5 - 0.5 * Math.cos(beat2Phase);

  // Structural Auto-Dolly (inspired by @congabuon 7720654744351411464)
  let baseDolly = 1.01;
  if (kind === 'declaration' || kind === 'closer') baseDolly = 0.74;
  else if (kind === 'error' || role === 'kime') baseDolly = 1.07;
  else if (kind === 'control' || role === 'branch') baseDolly = 0.89;

  let effMode = mode;
  if (mode === 'dynamic-choreo') {
    if (role === 'intro' || role === 'outro') effMode = 'editorial-steady';
    else if (role === 'branch') effMode = 'jizura-arc-crane';
    else if (role === 'kime' || role === 'accent') effMode = 'jizura-windup-dolly';
    else effMode = 'congabuon-gimbal';
  }

  switch (effMode) {
    case 'jizura-arc-crane': {
      // JIZURA xqArcSweep + xqCraneUp
      return {
        rotX: 16.5 - Math.cos(tSec * 0.50) * 3.2,
        rotY: Math.sin(tSec * 0.65) * 5.8,
        rotZ: Math.sin(tSec * 0.55) * 4.2,
        scale: baseDolly + Math.sin(tSec * 0.42) * 0.025 + beatBreath * 0.012,
        offX: Math.sin(tSec * 0.65) * 26,
        offY: -Math.cos(tSec * 0.65) * 16,
        skewX: Math.sin(tSec * 0.65) * 0.7,
        omegaRot: 2.6,
        omegaScale: 3.0,
      };
    }

    case 'jizura-windup-dolly': {
      // JIZURA xqWindUp + xqHeartbeat
      const sMs = line?.startMs ?? 0;
      const eMs = line?.endMs ?? sMs + 1600;
      const dur = Math.max(350, eMs - sMs);
      const lt = Math.max(0, timeMs - sMs);
      let dollyOffset = 0;
      if (role === 'kime' || role === 'accent') {
        const pullDur = Math.min(280, dur * 0.22);
        const pushDur = Math.max(320, dur * 0.42);
        const back = Math.sin(clamp01(lt / pullDur) * Math.PI);
        const push = easeInOutCubic(clamp01((lt - pullDur * 0.6) / pushDur));
        dollyOffset = -0.05 * back + 0.11 * push;
      }
      return {
        rotX: 12.8 + (1 - beatBreath) * 2.0,
        rotY: -2.4 + Math.sin(tSec * 0.48) * 3.4,
        rotZ: Math.sin(tSec * 0.42 - 0.3) * 4.6,
        scale: baseDolly + dollyOffset + beatBreath * 0.024,
        offX: Math.sin(tSec * 0.48) * 10,
        offY: -6 * beatBreath,
        skewX: 0,
        omegaRot: 3.0,
        omegaScale: 4.2,
      };
    }

    case 'editorial-steady': {
      return {
        rotX: BASE_POSE.rotX,
        rotY: BASE_POSE.rotY,
        rotZ: BASE_POSE.rotZ,
        scale: kind === 'declaration' || kind === 'closer' ? 0.80 : 1.01,
        offX: 0,
        offY: 0,
        skewX: 0,
        omegaRot: 2.8,
        omegaScale: 3.0,
      };
    }

    case 'congabuon-gimbal':
    default: {
      // Signature @congabuon continuous phrase-level sinusoidal orbit (-7.2°..+7.2°) + Auto-Dolly
      return {
        rotX: 14.0 + Math.sin(tSec * ((2 * Math.PI) / 12.5)) * 2.3,
        rotY: Math.cos(tSec * ((2 * Math.PI) / 19.0)) * -4.0,
        rotZ: Math.sin(tSec * ((2 * Math.PI) / 15.5) - 0.55) * 7.2,
        scale: baseDolly + beatBreath * 0.012,
        offX: 0,
        offY: 0,
        skewX: 0,
        omegaRot: 2.8,
        omegaScale: 3.2,
      };
    }
  }
}

function computeRawTarget(
  lines: CodeLine[],
  tMs: number,
  indentSpaces: number,
  charWidth: number,
  lineHeightPx: number,
): { caretX: number; targetY: number } {
  if (lines.length === 0) return { caretX: 0, targetY: 0 };

  const activeIdx = getActiveLineIndexSmooth(lines, tMs);
  const line = lines[activeIdx];
  const lineCaretX = (ln: CodeLine, ms: number) =>
    ln.indent * indentSpaces * charWidth + getContinuousCharProgress(ln, ms) * charWidth;

  // Check transition window from line `i` -> `i+1` (either lookahead or early arrival)
  const checkTransition = (i: number): { caretX: number; targetY: number } | null => {
    if (i < 0 || i + 1 >= lines.length) return null;
    const prev = lines[i];
    const next = lines[i + 1];
    const winStart = Math.max(prev.endMs + 20, next.startMs - 320);
    const winEnd = next.startMs + 90;
    if (winEnd <= winStart || tMs < winStart || tMs > winEnd) return null;
    const u = easeInOutCubic((tMs - winStart) / (winEnd - winStart));
    const fromX = lineCaretX(prev, Math.min(prev.endMs + 65, Math.max(winStart, tMs)));
    const toX = lineCaretX(next, winEnd);
    const fromY = i * lineHeightPx;
    const toY = (i + 1) * lineHeightPx;
    return {
      caretX: fromX + (toX - fromX) * u,
      targetY: fromY + (toY - fromY) * u,
    };
  };

  const prevTrans = checkTransition(activeIdx - 1);
  if (prevTrans) return prevTrans;

  const nextTrans = checkTransition(activeIdx);
  if (nextTrans) return nextTrans;

  return {
    caretX: line ? lineCaretX(line, tMs) : 0,
    targetY: activeIdx * lineHeightPx,
  };
}

/**
 * Deterministically precompute the entire song's camera gimbal trajectory at 250 Hz (dt=4ms),
 * storing all 4ms steps directly in typed arrays for O(1) Catmull-Rom lookup at any FPS.
 */
export function precomputeGimbalTrack(params: {
  lines: CodeLine[];
  choreoByLine: Map<number, LineChoreography>;
  interludes: InterludeSpan[];
  durationMs: number;
  bpm: number;
  fontSize: number;
  indentSpaces: number;
  lineHeightPx: number;
  stageWidth: number;
  preset: string;
  cameraMode: CameraModeId;
  cameraMotion: number;
  showInterludeBar: boolean;
}): GimbalTrack {
  const {
    lines,
    choreoByLine,
    interludes,
    durationMs,
    bpm,
    fontSize,
    indentSpaces,
    lineHeightPx,
    stageWidth,
    preset,
    cameraMode,
    cameraMotion,
    showInterludeBar,
  } = params;

  const dtMs = 4; // 250 Hz exact integration
  const dt = dtMs / 1000;
  const sampleStepMs = 4;
  const totalMs = Math.max(1000, durationMs + 500);
  const count = Math.ceil(totalMs / sampleStepMs) + 2;

  const camXArr = new Float32Array(count);
  const camYArr = new Float32Array(count);
  const rotXArr = new Float32Array(count);
  const rotYArr = new Float32Array(count);
  const rotZArr = new Float32Array(count);
  const scaleArr = new Float32Array(count);
  const offXArr = new Float32Array(count);
  const offYArr = new Float32Array(count);
  const skewXArr = new Float32Array(count);

  const charWidth = fontSize * 0.602;
  const k = clamp01(cameraMotion);

  // Initialize springs cleanly at t=0 target
  const line0 = lines[0];
  const ch0 = line0 ? choreoByLine.get(line0.lineIndex) : undefined;
  const initPose = computeTargetPose(cameraMode, 0, line0, ch0, 0, bpm);
  const initCaret = line0 ? line0.indent * indentSpaces * charWidth : 0;
  const initCamX = preset === 'macos-split-console'
    ? softExcess(initCaret - stageWidth * 0.62, 90)
    : 0.16 * initCaret + 0.84 * softExcess(initCaret - stageWidth * 0.28, 140);

  let gX = initCamX;
  let gY = 0;
  let pX = initCamX;
  let vX = 0;
  let pY = 0;
  let vY = 0;
  let pRotX = BASE_POSE.rotX + (initPose.rotX - BASE_POSE.rotX) * k;
  let vRotX = 0;
  let pRotY = BASE_POSE.rotY + (initPose.rotY - BASE_POSE.rotY) * k;
  let vRotY = 0;
  let pRotZ = BASE_POSE.rotZ + (initPose.rotZ - BASE_POSE.rotZ) * k;
  let vRotZ = 0;
  let pScale = BASE_POSE.scale + (initPose.scale - BASE_POSE.scale) * k;
  let vScale = 0;
  let pOffX = initPose.offX * k;
  let vOffX = 0;
  let pOffY = initPose.offY * k;
  let vOffY = 0;
  let pSkewX = initPose.skewX * k;
  let vSkewX = 0;

  let nextSampleIdx = 0;
  for (let tMs = 0; tMs <= totalMs + dtMs; tMs += dtMs) {
    while (nextSampleIdx < count && tMs >= nextSampleIdx * sampleStepMs) {
      camXArr[nextSampleIdx] = pX;
      camYArr[nextSampleIdx] = pY;
      rotXArr[nextSampleIdx] = pRotX;
      rotYArr[nextSampleIdx] = pRotY;
      rotZArr[nextSampleIdx] = pRotZ;
      scaleArr[nextSampleIdx] = pScale;
      offXArr[nextSampleIdx] = pOffX;
      offYArr[nextSampleIdx] = pOffY;
      skewXArr[nextSampleIdx] = pSkewX;
      nextSampleIdx++;
    }
    if (nextSampleIdx >= count) break;

    const activeIdx = getActiveLineIndexSmooth(lines, tMs);
    const line = lines[activeIdx];
    const ch = line ? choreoByLine.get(line.lineIndex) : undefined;
    const interlude = showInterludeBar ? findActiveInterlude(interludes, tMs) : null;

    let caretX = 0;
    let targetY = activeIdx * lineHeightPx;

    if (interlude) {
      const spanProg = clamp01((tMs - interlude.startMs) / Math.max(400, interlude.endMs - interlude.startMs));
      const barChars = 15 + spanProg * 12;
      caretX = (line ? Math.max(1, line.indent) : 1) * indentSpaces * charWidth + barChars * charWidth;
      targetY = (activeIdx + 0.85) * lineHeightPx;
    } else {
      const raw = computeRawTarget(lines, tMs, indentSpaces, charWidth, lineHeightPx);
      caretX = raw.caretX;
      targetY = raw.targetY;
    }

    const targetX = preset === 'macos-split-console'
      ? softExcess(caretX - stageWidth * 0.62, 90)
      : 0.16 * caretX + 0.84 * softExcess(caretX - stageWidth * 0.28, 140);

    // 3rd-order C2 cinema gimbal: smooth target guide -> critically-damped spring
    const guideRateX = 7.4;
    const guideRateY = 8.4;
    gX += (targetX - gX) * (1 - Math.exp(-guideRateX * dt));
    gY += (targetY - gY) * (1 - Math.exp(-guideRateY * dt));
    [pX, vX] = stepCriticallyDamped(pX, vX, gX, 7.2, dt);
    [pY, vY] = stepCriticallyDamped(pY, vY, gY, 8.0, dt);

    const tp = computeTargetPose(cameraMode, tMs / 1000, line, ch, tMs, bpm);
    const tRotX = BASE_POSE.rotX + (tp.rotX - BASE_POSE.rotX) * k;
    const tRotY = BASE_POSE.rotY + (tp.rotY - BASE_POSE.rotY) * k;
    const tRotZ = BASE_POSE.rotZ + (tp.rotZ - BASE_POSE.rotZ) * k;
    const tScale = BASE_POSE.scale + (tp.scale - BASE_POSE.scale) * k;
    const tOffX = tp.offX * k;
    const tOffY = tp.offY * k;
    const tSkewX = tp.skewX * k;

    [pRotX, vRotX] = stepCriticallyDamped(pRotX, vRotX, tRotX, tp.omegaRot, dt);
    [pRotY, vRotY] = stepCriticallyDamped(pRotY, vRotY, tRotY, tp.omegaRot, dt);
    [pRotZ, vRotZ] = stepCriticallyDamped(pRotZ, vRotZ, tRotZ, tp.omegaRot, dt);
    [pScale, vScale] = stepCriticallyDamped(pScale, vScale, tScale, tp.omegaScale, dt);
    [pOffX, vOffX] = stepCriticallyDamped(pOffX, vOffX, tOffX, tp.omegaRot, dt);
    [pOffY, vOffY] = stepCriticallyDamped(pOffY, vOffY, tOffY, tp.omegaRot, dt);
    [pSkewX, vSkewX] = stepCriticallyDamped(pSkewX, vSkewX, tSkewX, tp.omegaRot, dt);
  }

  return {
    sampleStepMs,
    count,
    camX: camXArr,
    camY: camYArr,
    rotX: rotXArr,
    rotY: rotYArr,
    rotZ: rotZArr,
    scale: scaleArr,
    offX: offXArr,
    offY: offYArr,
    skewX: skewXArr,
  };
}

function catmullRom(arr: Float32Array, i0: number, i1: number, maxIdx: number, t: number): number {
  const im = Math.max(0, i0 - 1);
  const ip = Math.min(maxIdx, i1 + 1);
  const p0 = arr[im];
  const p1 = arr[i0];
  const p2 = arr[i1];
  const p3 = arr[ip];
  const t2 = t * t;
  const t3 = t2 * t;
  return 0.5 * (
    (2 * p1) +
    (-p0 + p2) * t +
    (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 +
    (-p0 + 3 * p1 - 3 * p2 + p3) * t3
  );
}

/** O(1) cubic Catmull-Rom lookup at any arbitrary timeMs (30fps / 60fps / scrub). */
export function sampleGimbalAt(track: GimbalTrack, timeMs: number): GimbalSample {
  const maxIdx = Math.max(0, track.count - 1);
  const f = Math.max(0, Math.min(maxIdx, timeMs / track.sampleStepMs));
  const i0 = Math.floor(f);
  const i1 = Math.min(maxIdx, i0 + 1);
  const a = f - i0;

  return {
    camX: catmullRom(track.camX, i0, i1, maxIdx, a),
    camY: catmullRom(track.camY, i0, i1, maxIdx, a),
    rotX: catmullRom(track.rotX, i0, i1, maxIdx, a),
    rotY: catmullRom(track.rotY, i0, i1, maxIdx, a),
    rotZ: catmullRom(track.rotZ, i0, i1, maxIdx, a),
    scale: catmullRom(track.scale, i0, i1, maxIdx, a),
    offX: catmullRom(track.offX, i0, i1, maxIdx, a),
    offY: catmullRom(track.offY, i0, i1, maxIdx, a),
    skewX: catmullRom(track.skewX, i0, i1, maxIdx, a),
  };
}
