import type { CameraRigId, CodeLine, LineChoreography } from '../types';

export interface CameraPose {
  rotX: number;
  rotY: number;
  rotZ: number;
  scale: number;
  offX: number;
  offY: number;
  skewX: number;
}

const BASE_POSE: CameraPose = {
  rotX: 14.0,
  rotY: -3.5,
  rotZ: 4.6,
  scale: 1.0,
  offX: 0,
  offY: 0,
  skewX: 0,
};

function clamp01(v: number): number {
  return Math.max(0, Math.min(1, v));
}

function easeOutCubic(t: number): number {
  const k = clamp01(t);
  return 1 - Math.pow(1 - k, 3);
}

function easeInOutCubic(t: number): number {
  const k = clamp01(t);
  return k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
}

// Single-rig pose at timeMs (inspired by 852wa/JIZURA/src/11p_x2_camtr.js)
function sampleRigPose(
  rig: CameraRigId,
  line: CodeLine | undefined,
  timeMs: number,
  bpm: number,
  bass: number,
  isKinetic: boolean,
): CameraPose {
  const sMs = line?.startMs ?? 0;
  const eMs = line?.endMs ?? sMs + 1500;
  const dur = Math.max(300, eMs - sMs);
  const lt = Math.max(0, timeMs - sMs);
  const u = clamp01(lt / dur);
  const beatLenMs = 60000 / Math.max(60, bpm || 120);
  const beat2Phase = (timeMs / (beatLenMs * 2)) * Math.PI * 2;

  switch (rig) {
    case 'slant-left':
      return {
        rotX: 13.0 + Math.sin(u * Math.PI) * 1.4,
        rotY: 4.2 - u * 1.2,
        rotZ: -3.6 + Math.sin(u * Math.PI) * 0.6,
        scale: 1.02 + bass * 0.015,
        offX: 14 * Math.sin(u * Math.PI),
        offY: -8,
        skewX: -0.4 * Math.sin(u * Math.PI),
      };

    case 'arc-sweep': {
      const e = (u * 0.5 + (0.5 - 0.5 * Math.cos(u * Math.PI)) * 0.5) * 2 - 1;
      return {
        rotX: 12.2 + 3.2 * (1 - e * e),
        rotY: -5.2 + 9.4 * easeInOutCubic(u),
        rotZ: 2.3 + 3.1 * easeInOutCubic(u),
        scale: 1.035 + 0.02 * (1 - e * e),
        offX: e * 24,
        offY: -18 * (1 - e * e),
        skewX: e * 0.8,
      };
    }

    case 'windup-crash': {
      // JIZURA xqWindUp + damped spring impact shake on throw Error / kime
      const windDur = Math.min(200, dur * 0.22);
      const pushDur = Math.max(240, dur * 0.38);
      const back = easeOutCubic(lt / windDur);
      const push = easeInOutCubic((lt - windDur) / pushDur);
      const tSec = lt / 1000;
      const spring = tSec < 0.7 ? Math.exp(-tSec * 7.5) * Math.cos(tSec * 21.0) : 0;
      const scaleVal = 1.0 - 0.045 * back + 0.155 * push + (isKinetic ? 0.03 : 0.01) * spring;
      return {
        rotX: 10.5 + 3.5 * back - 4.2 * push,
        rotY: -2.2 + 1.8 * spring,
        rotZ: (isKinetic ? 6.0 : 4.8) * (1 - 0.35 * push) + spring * 2.1,
        scale: scaleVal,
        offX: spring * (isKinetic ? 26 : 16),
        offY: -10 * push + spring * 10,
        skewX: spring * (isKinetic ? 2.4 : 1.3),
      };
    }

    case 'top-inspect':
      return {
        rotX: 21.5 + Math.sin(u * Math.PI) * 1.8,
        rotY: -1.5 + Math.cos(u * Math.PI) * 1.2,
        rotZ: 1.4,
        scale: 0.93 + 0.02 * u,
        offX: -18,
        offY: -14,
        skewX: 0,
      };

    case 'beat-breath': {
      const breath = 0.5 - 0.5 * Math.cos(beat2Phase);
      return {
        rotX: 13.8 + breath * 1.2,
        rotY: -3.2 + Math.sin(beat2Phase * 0.5) * 1.8,
        rotZ: 4.2 + Math.sin(beat2Phase * 0.5) * 0.9,
        scale: 1.0 + 0.045 * breath,
        offX: Math.sin(beat2Phase * 0.5) * 12,
        offY: -6 * breath,
        skewX: 0,
      };
    }

    case 'slant-right':
    default:
      return {
        rotX: 14.0 + Math.sin(u * Math.PI) * 0.9,
        rotY: -3.5 + u * 0.9,
        rotZ: 4.6 - Math.sin(u * Math.PI) * 0.5,
        scale: 1.0 + u * 0.02 + bass * 0.014,
        offX: -10 * Math.sin(u * Math.PI),
        offY: 0,
        skewX: 0.3 * Math.sin(u * Math.PI),
      };
  }
}

function getActiveIdxAt(lines: CodeLine[], timeMs: number): number {
  let active = 0;
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].startMs <= timeMs + 40) active = i;
    else break;
  }
  return active;
}

/**
 * Deterministic lookback-smoothed 3D camera pose (no state carried between frames).
 */
export function computeCameraPose3D(params: {
  lines: CodeLine[];
  choreoByLine: Map<number, LineChoreography>;
  timeMs: number;
  startOffsetMs: number;
  bpm: number;
  bass: number;
  cameraMotion: number;
  isCyber: boolean;
  isKinetic: boolean;
  isHologram: boolean;
}): CameraPose {
  const { lines, choreoByLine, timeMs, startOffsetMs, bpm, bass, cameraMotion, isCyber, isKinetic, isHologram } = params;
  const k = Math.max(0, Math.min(1, cameraMotion));

  if (k < 0.02 || lines.length === 0) {
    return {
      ...BASE_POSE,
      scale: 1 + bass * 0.014,
      rotZ: BASE_POSE.rotZ + (bass - 0.25) * 0.4,
    };
  }

  // JIZURA kinetic preset transitions faster/snappier than smooth macro preset
  const samples = isKinetic ? 7 : 14;
  const stepMs = isKinetic ? 22 : 34;
  const decay = isKinetic ? 0.36 : 0.25;

  let wSum = 0;
  const acc: CameraPose = { rotX: 0, rotY: 0, rotZ: 0, scale: 0, offX: 0, offY: 0, skewX: 0 };

  for (let i = 0; i < samples; i++) {
    const tLook = Math.max(startOffsetMs, timeMs - i * stepMs);
    const wt = Math.exp(-i * decay);
    const idx = getActiveIdxAt(lines, tLook);
    const ln = lines[idx];
    const ch = ln ? choreoByLine.get(ln.lineIndex) : undefined;
    const rig: CameraRigId = ch?.cameraRig || (isHologram ? 'top-inspect' : 'slant-right');
    const p = sampleRigPose(rig, ln, tLook, bpm, bass, isKinetic);
    acc.rotX += p.rotX * wt;
    acc.rotY += p.rotY * wt;
    acc.rotZ += p.rotZ * wt;
    acc.scale += p.scale * wt;
    acc.offX += p.offX * wt;
    acc.offY += p.offY * wt;
    acc.skewX += p.skewX * wt;
    wSum += wt;
  }

  const inv = 1 / Math.max(1e-6, wSum);
  const smoothed: CameraPose = {
    rotX: acc.rotX * inv,
    rotY: acc.rotY * inv,
    rotZ: acc.rotZ * inv,
    scale: acc.scale * inv,
    offX: acc.offX * inv,
    offY: acc.offY * inv,
    skewX: acc.skewX * inv,
  };

  // Blend smoothly with BASE_POSE based on user's cameraMotion slider
  const beatWobble = isCyber ? (bass - 0.3) * 0.95 : (bass - 0.25) * 0.48;
  const beatScale = 1 + bass * (isCyber ? 0.032 : isKinetic ? 0.028 : 0.018);

  return {
    rotX: BASE_POSE.rotX + (smoothed.rotX - BASE_POSE.rotX) * k,
    rotY: BASE_POSE.rotY + (smoothed.rotY - BASE_POSE.rotY) * k,
    rotZ: BASE_POSE.rotZ + (smoothed.rotZ - BASE_POSE.rotZ) * k + beatWobble,
    scale: (BASE_POSE.scale + (smoothed.scale - BASE_POSE.scale) * k) * beatScale,
    offX: smoothed.offX * k,
    offY: smoothed.offY * k,
    skewX: smoothed.skewX * k,
  };
}
