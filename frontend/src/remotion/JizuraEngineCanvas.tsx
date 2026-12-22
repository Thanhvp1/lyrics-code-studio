import React, { useEffect, useMemo, useRef, useState } from 'react';
import { continueRender, delayRender } from 'remotion';
import type { BeatData } from '../types';

interface JizuraScheme {
  bg?: string;
  [key: string]: unknown;
}

interface JizuraPlan {
  W: number;
  H: number;
  keyBg?: string | null;
  style?: { schemes?: JizuraScheme[] };
  cuts?: Array<{ start: number; end: number; scheme?: number }>;
  [key: string]: unknown;
}

interface JizuraRendererInstance {
  frame: (
    ctx: CanvasRenderingContext2D,
    plan: JizuraPlan,
    t: number,
    opt?: Record<string, unknown>,
  ) => void;
}

interface JizuraGlobal {
  Renderer: new () => JizuraRendererInstance;
  plan: (project: Record<string, unknown>, audio: Record<string, unknown> | null) => JizuraPlan;
  cutAt?: (plan: JizuraPlan, t: number) => { scheme?: number } | null;
  lum?: (hex: string) => number;
  ensureFonts?: (text: string, fontKeys?: string[]) => Promise<unknown>;
  fontsOfPlan?: (plan: JizuraPlan) => string[];
}

declare global {
  interface Window {
    J?: JizuraGlobal;
  }
}

const HUD_CHARS = '0123456789:./-_()【】・No.LYRICRECUNTITLEDXYlinebpminterlude—─／ ';

function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

let engineLoadPromise: Promise<JizuraGlobal> | null = null;

function resolveEngineUrl(): string {
  try {
    return new URL('./jizura_engine.js', window.location.href).href;
  } catch {
    return '/jizura_engine.js';
  }
}

function loadJizuraEngine(): Promise<JizuraGlobal> {
  if (typeof window !== 'undefined' && window.J && typeof window.J.plan === 'function') {
    return Promise.resolve(window.J);
  }
  if (engineLoadPromise) return engineLoadPromise;

  engineLoadPromise = new Promise<JizuraGlobal>((resolve, reject) => {
    const primaryUrl = resolveEngineUrl();
    const attach = (url: string, allowFallback: boolean) => {
      const s = document.createElement('script');
      s.src = url;
      s.async = true;
      s.onload = () => {
        if (window.J && typeof window.J.plan === 'function') {
          resolve(window.J);
        } else {
          reject(new Error('jizura_engine.js loaded but window.J.plan is missing'));
        }
      };
      s.onerror = () => {
        if (allowFallback && url !== '/jizura_engine.js') {
          attach('/jizura_engine.js', false);
        } else {
          engineLoadPromise = null;
          reject(new Error(`Failed to load ${url}`));
        }
      };
      document.head.appendChild(s);
    };
    attach(primaryUrl, true);
  });

  return engineLoadPromise;
}

function createDeterministicRenderer(J: JizuraGlobal, seed: number): JizuraRendererInstance {
  const origRandom = Math.random;
  Math.random = mulberry32(seed || 123456789);
  try {
    return new J.Renderer();
  } finally {
    Math.random = origRandom;
  }
}

function buildAudioLike(
  jizuraProject: Record<string, unknown>,
  beats: BeatData | undefined,
): Record<string, unknown> | null {
  const studio = (jizuraProject._studioMeta || {}) as Record<string, unknown>;
  const beatsSec = Array.isArray(studio.beatsSec)
    ? (studio.beatsSec as number[])
    : Array.isArray(beats?.beatsMs)
      ? beats.beatsMs.map((ms) => ms / 1000)
      : [];
  const rawEnergy = Array.isArray(studio.energy)
    ? (studio.energy as number[])
    : Array.isArray(beats?.bassEnvelope)
      ? beats.bassEnvelope.map((v) => Math.max(0, Math.min(1, v / 100)))
      : [];
  const energyRate = Number(studio.energyRate || beats?.fps || 30);
  const bpm = Number(studio.bpm || beats?.bpm || 0);
  const duration = Number(studio.durationSec || 0);

  if (!beatsSec.length && !rawEnergy.length && !bpm) return null;
  return {
    name: 'master_audio.wav',
    duration: duration > 0 ? duration : beatsSec.length ? beatsSec[beatsSec.length - 1] + 2 : 30,
    bpm: bpm > 0 ? bpm : 120,
    beats: beatsSec,
    energy: new Float32Array(rawEnergy),
    energyRate,
  };
}

export const JizuraEngineCanvas: React.FC<{
  jizuraProject: Record<string, unknown>;
  beats?: BeatData;
  width: number;
  height: number;
  timeMs: number;
  layer?: 'full' | 'back';
}> = ({ jizuraProject, beats, width, height, timeMs, layer = 'full' }) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const offRef = useRef<HTMLCanvasElement | null>(null);
  const rendererRef = useRef<{ seed: number; inst: JizuraRendererInstance } | null>(null);
  const [J, setJ] = useState<JizuraGlobal | null>(
    typeof window !== 'undefined' && window.J && typeof window.J.plan === 'function' ? window.J : null,
  );
  const [handle] = useState<number>(() => delayRender('Loading JIZURA engine & fonts'));
  const continuedRef = useRef(false);

  const seed = Number(jizuraProject.seed || 123456789);
  const projectKey = useMemo(() => JSON.stringify(jizuraProject), [jizuraProject]);

  useEffect(() => {
    let alive = true;
    loadJizuraEngine()
      .then(async (loaded) => {
        if (!alive) return;
        const audioLike = buildAudioLike(jizuraProject, beats);
        const plan = loaded.plan(jizuraProject, audioLike);
        if (loaded.ensureFonts) {
          const text =
            String(jizuraProject.lyrics || '') +
            String(jizuraProject.title || '') +
            String(jizuraProject.artist || '') +
            HUD_CHARS;
          const keys = loaded.fontsOfPlan ? loaded.fontsOfPlan(plan) : undefined;
          try {
            await loaded.ensureFonts(text, keys);
          } catch {
            // proceed with fallback fonts
          }
        }
        if (!alive) return;
        setJ(loaded);
        if (!continuedRef.current) {
          continuedRef.current = true;
          continueRender(handle);
        }
      })
      .catch(() => {
        if (!alive) return;
        if (!continuedRef.current) {
          continuedRef.current = true;
          continueRender(handle);
        }
      });
    return () => {
      alive = false;
    };
  }, [handle, projectKey]);

  const plan = useMemo(() => {
    if (!J) return null;
    try {
      const audioLike = buildAudioLike(jizuraProject, beats);
      return J.plan(jizuraProject, audioLike);
    } catch {
      return null;
    }
  }, [J, projectKey, beats]);

  useEffect(() => {
    const cv = canvasRef.current;
    if (!cv || !J || !plan) return;
    if (cv.width !== width || cv.height !== height) {
      cv.width = width;
      cv.height = height;
    }
    const ctx = cv.getContext('2d');
    if (!ctx) return;

    if (!rendererRef.current || rendererRef.current.seed !== seed) {
      rendererRef.current = { seed, inst: createDeterministicRenderer(J, seed) };
    }
    const R = rendererRef.current.inst;
    const tSec = Math.max(0, timeMs / 1000);
    const scale = width / Math.max(1, plan.W || width);

    if (layer === 'full') {
      R.frame(ctx, plan, tSec, { scale });
      return;
    }

    // Hybrid 'back' layer: opaque style scheme base + transparent JIZURA background & back decorations
    const schemes = plan.style?.schemes || [{ bg: '#05070e' }];
    const activeCut = J.cutAt ? J.cutAt(plan, tSec) : null;
    const sc = schemes[(activeCut?.scheme || 0) % schemes.length] || schemes[0] || { bg: '#05070e' };
    const bgHex = String(sc.bg || '#05070e');

    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = 'source-over';
    if (plan.keyBg && plan.keyBg !== 'off') {
      ctx.fillStyle = '#000000';
      ctx.fillRect(0, 0, width, height);
    } else {
      ctx.fillStyle = bgHex;
      ctx.fillRect(0, 0, width, height);
      const g = ctx.createRadialGradient(width / 2, height * 0.45, 0, width / 2, height / 2, Math.hypot(width, height) * 0.6);
      const lum = J.lum ? J.lum(bgHex) : 0.1;
      g.addColorStop(0, lum < 0.5 ? 'rgba(255,255,255,0.045)' : 'rgba(255,255,255,0.10)');
      g.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, width, height);
    }
    ctx.restore();

    let off = offRef.current;
    if (!off) {
      off = document.createElement('canvas');
      offRef.current = off;
    }
    if (off.width !== width || off.height !== height) {
      off.width = width;
      off.height = height;
    }
    const offCtx = off.getContext('2d');
    if (offCtx) {
      R.frame(offCtx, plan, tSec, { scale, transparent: true, layer: 'back' });
      ctx.drawImage(off, 0, 0);
    }
  }, [J, plan, seed, width, height, timeMs, layer]);

  return (
    <canvas
      ref={canvasRef}
      width={width}
      height={height}
      style={{
        position: 'absolute',
        inset: 0,
        width: '100%',
        height: '100%',
        display: 'block',
        pointerEvents: 'none',
        zIndex: 0,
      }}
    />
  );
};
