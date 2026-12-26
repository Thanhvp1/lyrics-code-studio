import React, { useEffect, useMemo, useRef, useState } from 'react';
import { AbsoluteFill, Audio, continueRender, delayRender, useCurrentFrame, useVideoConfig } from 'remotion';
import type { CommentHookCard, LyricCoupletSpec, ProjectData } from '../types';

interface NeonWaterRemixStageProps {
  project: ProjectData;
  audioUrl?: string | null;
  includeAudio?: boolean;
  startOffsetMs?: number;
  backdropUrl?: string | null;
}

const FONT_DEFS = [
  { family: 'LCSCalistoga', file: 'Calistoga-Regular.ttf', weight: '400' },
  { family: 'LCSDancingScript', file: 'DancingScript-Bold.ttf', weight: '700' },
  { family: 'LCSBeVietnam', file: 'BeVietnamPro-SemiBold.ttf', weight: '600' },
] as const;

let fontLoadPromise: Promise<void> | null = null;

function buildFontCandidateUrls(file: string): string[] {
  const out: string[] = [];
  if (typeof window !== 'undefined') {
    try {
      out.push(new URL(`./fonts/${file}`, window.location.href).href);
    } catch {
      // ignore
    }
    try {
      out.push(new URL(`/fonts/${file}`, window.location.origin).href);
    } catch {
      // ignore
    }
  }
  out.push(`/fonts/${file}`);
  return Array.from(new Set(out));
}

function ensureNeonWaterFonts(): Promise<void> {
  if (fontLoadPromise) return fontLoadPromise;
  if (typeof document === 'undefined' || typeof FontFace === 'undefined') {
    return Promise.resolve();
  }
  fontLoadPromise = Promise.all(
    FONT_DEFS.map(async ({ family, file, weight }) => {
      const already = Array.from(document.fonts).some((f) => f.family.replace(/['"]/g, '') === family && f.status === 'loaded');
      if (already) return;
      for (const url of buildFontCandidateUrls(file)) {
        try {
          const ff = new FontFace(family, `url("${url}") format("truetype")`, { weight, style: 'normal' });
          await ff.load();
          document.fonts.add(ff);
          return;
        } catch {
          // try next candidate URL
        }
      }
    }),
  ).then(() => document.fonts.ready).then(() => undefined);
  return fontLoadPromise;
}

function sampleEnv(env: number[] | undefined, envFps: number, timeMs: number): number {
  if (!env || env.length === 0) return 0.35;
  const f = (timeMs / 1000) * (envFps || 30);
  const idx = Math.max(0, Math.min(env.length - 1, Math.floor(f)));
  const nxt = Math.min(env.length - 1, idx + 1);
  const frac = Math.max(0, Math.min(1, f - idx));
  return (env[idx] * (1 - frac) + env[nxt] * frac) / 100;
}

function clamp01(v: number): number {
  return v <= 0 ? 0 : v >= 1 ? 1 : v;
}

function hash01(seed: number, a: number): number {
  let x = (Math.imul(seed | 0, 374761393) + Math.imul(a | 0, 668265263)) | 0;
  x = Math.imul(x ^ (x >>> 13), 1274126177);
  return ((x ^ (x >>> 16)) >>> 0) / 4294967296;
}

function splitTitleFallback(title: string): string[] {
  const clean = (title || 'LYRICS REMIX')
    .replace(/#\S+/g, ' ')
    .replace(/\([^)]*\)|\[[^\]]*\]/g, ' ')
    .split(/\s+[-–—|]\s+/)[0]
    .replace(/\s+/g, ' ')
    .trim()
    .toUpperCase();
  const words = clean.split(' ').filter(Boolean);
  if (words.length <= 2) return [clean || 'LYRICS REMIX'];
  if (words.length === 3) return [words[0], `${words[1]} ${words[2]}`];
  let best = Math.floor(words.length / 2);
  let bestDiff = 1e9;
  for (let i = 1; i < words.length; i++) {
    const l1 = words.slice(0, i).join(' ');
    const l2 = words.slice(i).join(' ');
    const diff = Math.abs(l1.length - l2.length);
    if (diff < bestDiff) {
      bestDiff = diff;
      best = i;
    }
  }
  return [words.slice(0, best).join(' '), words.slice(best).join(' ')];
}

function buildCoupletsFallback(project: ProjectData): LyricCoupletSpec[] {
  const raw = (project.lines || []).filter(
    (ln) => !['declaration', 'closer', 'comment_glow'].includes(String(ln.kind)) && String(ln.lyricSource || '').trim(),
  );
  const out: LyricCoupletSpec[] = [];
  for (let i = 0; i < raw.length; i += 2) {
    const a = raw[i];
    const b = raw[i + 1];
    out.push({
      line1: String(a.lyricSource).trim(),
      line2: b ? String(b.lyricSource).trim() : '',
      startMs: a.startMs,
      endMs: b ? b.endMs : a.endMs,
    });
  }
  for (let i = 0; i < out.length - 1; i++) {
    if (out[i + 1].startMs > out[i].startMs) {
      out[i].endMs = out[i + 1].startMs;
    }
  }
  if (out.length) {
    out[out.length - 1].endMs = Math.max(out[out.length - 1].endMs, project.meta.durationMs || out[out.length - 1].endMs);
  }
  return out;
}

function drawRoundedRectPath(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number): void {
  const rad = Math.min(r, w * 0.5, h * 0.5);
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.lineTo(x + w - rad, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad);
  ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad);
  ctx.quadraticCurveTo(x, y, x + rad, y);
  ctx.closePath();
}

function drawHeartOutline(ctx: CanvasRenderingContext2D, cx: number, cy: number, size: number, color: string): void {
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = Math.max(2, size * 0.11);
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  const s = size * 0.5;
  ctx.beginPath();
  ctx.moveTo(cx, cy + s * 0.78);
  ctx.bezierCurveTo(cx - s * 1.25, cy + s * 0.05, cx - s * 1.05, cy - s * 0.92, cx, cy - s * 0.30);
  ctx.bezierCurveTo(cx + s * 1.05, cy - s * 0.92, cx + s * 1.25, cy + s * 0.05, cx, cy + s * 0.78);
  ctx.stroke();
  ctx.restore();
}

function drawThumbsDownOutline(ctx: CanvasRenderingContext2D, cx: number, cy: number, size: number, color: string): void {
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = Math.max(2, size * 0.11);
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  const s = size * 0.44;
  ctx.beginPath();
  // Cuff on right
  ctx.moveTo(cx + s * 0.85, cy - s * 0.72);
  ctx.lineTo(cx + s * 0.85, cy + s * 0.12);
  ctx.lineTo(cx + s * 0.45, cy + s * 0.12);
  ctx.lineTo(cx + s * 0.45, cy - s * 0.72);
  ctx.closePath();
  // Palm + thumb pointing down
  ctx.moveTo(cx + s * 0.45, cy - s * 0.68);
  ctx.lineTo(cx - s * 0.35, cy - s * 0.68);
  ctx.quadraticCurveTo(cx - s * 0.65, cy - s * 0.68, cx - s * 0.72, cy - s * 0.34);
  ctx.lineTo(cx - s * 0.82, cy + s * 0.10);
  ctx.quadraticCurveTo(cx - s * 0.82, cy + s * 0.30, cx - s * 0.56, cy + s * 0.30);
  ctx.lineTo(cx - s * 0.12, cy + s * 0.30);
  ctx.lineTo(cx - s * 0.20, cy + s * 0.72);
  ctx.quadraticCurveTo(cx - s * 0.20, cy + s * 0.90, cx - s * 0.02, cy + s * 0.88);
  ctx.lineTo(cx + s * 0.45, cy + s * 0.12);
  ctx.stroke();
  ctx.restore();
}

function drawCommentHookCard(
  ctx: CanvasRenderingContext2D,
  hook: CommentHookCard,
  W: number,
  H: number,
  timeMs: number,
  waterY: number,
): void {
  const dur = Math.max(400, hook.endMs - hook.startMs);
  const localMs = timeMs - hook.startMs;
  const fadeIn = clamp01(localMs / 280);
  const fadeOut = clamp01((dur - localMs) / 320);
  const alpha = Math.min(fadeIn, fadeOut);
  if (alpha <= 0.005) return;

  const isPortrait = H > W;
  const scale = isPortrait ? W / 1080 : W / 1920;
  const lines = String(hook.text || '').split('\n').filter(Boolean);
  const compact = Boolean(hook.compact) && lines.length === 1;

  const cardW = compact ? Math.round(W * (isPortrait ? 0.84 : 0.64)) : Math.round(W * (isPortrait ? 0.90 : 0.82));
  const cardH = Math.round((compact ? 250 : 300) * scale);
  const cardX = Math.round((W - cardW) * 0.5);
  const cardY = Math.round(waterY * 0.49 - cardH * 0.5 + (1 - fadeIn) * 18 * scale);

  // Subtle magenta ambient top glow
  const amb = ctx.createRadialGradient(W * 0.32, H * 0.16, 10, W * 0.32, H * 0.16, W * 0.55);
  amb.addColorStop(0, `rgba(195, 22, 130, ${(0.22 * alpha).toFixed(3)})`);
  amb.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = amb;
  ctx.fillRect(0, 0, W, waterY);

  ctx.save();
  ctx.globalAlpha = alpha;

  // Dark TikTok comment card container
  drawRoundedRectPath(ctx, cardX, cardY, cardW, cardH, 28 * scale);
  ctx.fillStyle = 'rgba(26, 26, 32, 0.94)';
  ctx.fill();
  ctx.lineWidth = Math.max(1.5, 2 * scale);
  ctx.strokeStyle = 'rgba(255, 255, 255, 0.08)';
  ctx.stroke();

  // Left glowing neon-pink avatar circle
  const avR = Math.round((compact ? 48 : 56) * scale);
  const avCx = cardX + Math.round((compact ? 94 : 104) * scale);
  const avCy = cardY + Math.round(cardH * 0.45);
  const halo = ctx.createRadialGradient(avCx, avCy, avR * 0.6, avCx, avCy, avR * 1.95);
  halo.addColorStop(0, 'rgba(255, 118, 206, 0.68)');
  halo.addColorStop(0.55, 'rgba(255, 84, 185, 0.22)');
  halo.addColorStop(1, 'rgba(255, 84, 185, 0)');
  ctx.fillStyle = halo;
  ctx.beginPath();
  ctx.arc(avCx, avCy, avR * 1.95, 0, Math.PI * 2);
  ctx.fill();

  const avGrad = ctx.createRadialGradient(avCx - avR * 0.2, avCy - avR * 0.25, avR * 0.1, avCx, avCy, avR);
  avGrad.addColorStop(0, '#ffe4f4');
  avGrad.addColorStop(0.55, '#f6a8d8');
  avGrad.addColorStop(1, '#c94c9d');
  ctx.fillStyle = avGrad;
  ctx.beginPath();
  ctx.arc(avCx, avCy, avR, 0, Math.PI * 2);
  ctx.fill();
  // Cute minimalist face eyes inside pink avatar
  ctx.fillStyle = 'rgba(34, 16, 42, 0.72)';
  ctx.beginPath();
  ctx.arc(avCx - avR * 0.28, avCy + avR * 0.05, avR * 0.09, 0, Math.PI * 2);
  ctx.arc(avCx + avR * 0.28, avCy + avR * 0.05, avR * 0.09, 0, Math.PI * 2);
  ctx.fill();

  // Author + · + Tác giả badge
  const textX = avCx + avR + Math.round(38 * scale);
  const authorY = cardY + Math.round((compact ? 84 : 78) * scale);
  const authorFont = Math.round(32 * scale);
  ctx.font = `600 ${authorFont}px "LCSBeVietnam", "DejaVu Sans", sans-serif`;
  ctx.textBaseline = 'alphabetic';
  ctx.textAlign = 'left';
  ctx.fillStyle = '#aeb0bd';
  const authorStr = `${hook.author || 'Creator'}  ·  `;
  ctx.fillText(authorStr, textX, authorY);
  const aw = ctx.measureText(authorStr).width;
  ctx.fillStyle = '#38bdf8';
  ctx.fillText(hook.badge || 'Tác giả', textX + aw, authorY);

  // Comment body lines
  const bodyFont = Math.round((compact ? 46 : 44) * scale);
  const bodyLH = Math.round(58 * scale);
  ctx.font = `600 ${bodyFont}px "LCSBeVietnam", "DejaVu Sans", sans-serif`;
  ctx.fillStyle = '#f8f8fb';
  const bodyY0 = authorY + Math.round((compact ? 64 : 58) * scale);
  const maxTextW = cardX + cardW - textX - 48 * scale;
  lines.forEach((ln, idx) => {
    ctx.fillText(ln, textX, bodyY0 + idx * bodyLH, maxTextW);
  });

  // Footer row: timeAgo + Trả lời | heart + thumbs-down
  const footY = cardY + cardH - Math.round(42 * scale);
  const footFont = Math.round(28 * scale);
  ctx.font = `600 ${footFont}px "LCSBeVietnam", "DejaVu Sans", sans-serif`;
  ctx.fillStyle = '#8b8e9c';
  const tAgo = `${hook.timeAgo || '1 giây'}     `;
  ctx.fillText(tAgo, textX, footY);
  ctx.fillStyle = '#a4a7b5';
  ctx.fillText('Trả lời', textX + ctx.measureText(tAgo).width, footY);

  const iconSize = Math.round(34 * scale);
  const thumbX = cardX + cardW - Math.round(70 * scale);
  const heartX = thumbX - Math.round(86 * scale);
  drawHeartOutline(ctx, heartX, footY - Math.round(10 * scale), iconSize, '#a6a8b6');
  drawThumbsDownOutline(ctx, thumbX, footY - Math.round(10 * scale), iconSize, '#a6a8b6');

  ctx.restore();
}

function drawCoupletText(
  ctx: CanvasRenderingContext2D,
  couplet: LyricCoupletSpec,
  cx: number,
  y1: number,
  y2: number,
  maxW: number,
  fontSize: number,
): void {
  const drawOne = (txt: string, y: number) => {
    if (!txt) return;
    let fs = fontSize;
    ctx.font = `600 ${fs}px "LCSBeVietnam", "DejaVu Sans", sans-serif`;
    while (fs > 22 && ctx.measureText(txt).width > maxW) {
      fs -= 2;
      ctx.font = `600 ${fs}px "LCSBeVietnam", "DejaVu Sans", sans-serif`;
    }
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.shadowColor = 'rgba(0, 0, 0, 0.92)';
    ctx.shadowBlur = 14;
    ctx.shadowOffsetY = 2;
    ctx.fillStyle = 'rgba(255, 245, 252, 0.96)';
    ctx.fillText(txt, cx, y);
    ctx.shadowBlur = 0;
    ctx.shadowOffsetY = 0;
    ctx.fillStyle = '#ffffff';
    ctx.fillText(txt, cx, y);
  };
  if (couplet.line2) {
    drawOne(couplet.line1, y1);
    drawOne(couplet.line2, y2);
  } else {
    drawOne(couplet.line1, (y1 + y2) * 0.5);
  }
}

function drawProceduralNightBackdrop(ctx: CanvasRenderingContext2D, W: number, H: number, waterY: number): void {
  // Subtle fallback night amber streetlamp bokeh on right side when no backdrop image is attached
  const lamp = ctx.createRadialGradient(W * 0.80, H * 0.42, 12, W * 0.80, H * 0.42, W * 0.28);
  lamp.addColorStop(0, 'rgba(255, 165, 68, 0.34)');
  lamp.addColorStop(0.38, 'rgba(130, 72, 24, 0.16)');
  lamp.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = lamp;
  ctx.fillRect(W * 0.45, 0, W * 0.55, waterY);

  // Abstract silhouette bust on right third
  ctx.fillStyle = 'rgba(18, 12, 14, 0.88)';
  ctx.beginPath();
  ctx.arc(W * 0.83, H * 0.44, H * 0.10, 0, Math.PI * 2);
  ctx.fill();
  ctx.beginPath();
  ctx.ellipse(W * 0.84, H * 0.72, H * 0.19, H * 0.22, -0.15, 0, Math.PI * 2);
  ctx.fill();
}

export const NeonWaterRemixStage: React.FC<NeonWaterRemixStageProps> = ({
  project,
  audioUrl,
  includeAudio = false,
  startOffsetMs = 0,
  backdropUrl = null,
}) => {
  const frame = useCurrentFrame();
  const { width, height, fps } = useVideoConfig();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const buffersRef = useRef<{
    upper: HTMLCanvasElement;
    coupletA: HTMLCanvasElement;
    coupletB: HTMLCanvasElement;
  } | null>(null);

  const resolvedBackdropUrl = backdropUrl || project.meta?.backdropUrl || null;
  const [assetsReady, setAssetsReady] = useState(false);
  const backdropImgRef = useRef<HTMLImageElement | null>(null);

  // Deterministic asset loading guarded by Remotion delayRender / continueRender
  useEffect(() => {
    let cancelled = false;
    const handle = delayRender('neon-water-remix-assets');
    const loadImg = (src: string | null): Promise<HTMLImageElement | null> => {
      if (!src) return Promise.resolve(null);
      return new Promise((resolve) => {
        const img = new Image();
        img.crossOrigin = 'anonymous';
        img.onload = () => resolve(img);
        img.onerror = () => resolve(null);
        img.src = src;
      });
    };
    Promise.all([ensureNeonWaterFonts(), loadImg(resolvedBackdropUrl)])
      .then(([, img]) => {
        if (!cancelled) {
          backdropImgRef.current = img;
          setAssetsReady(true);
        }
      })
      .catch(() => {
        if (!cancelled) setAssetsReady(true);
      })
      .finally(() => {
        continueRender(handle);
      });
    return () => {
      cancelled = true;
    };
  }, [resolvedBackdropUrl]);

  const titleLines = useMemo(() => {
    const ml = project.meta?.titleLines;
    if (Array.isArray(ml) && ml.length) return ml.map((s) => String(s).trim()).filter(Boolean);
    return splitTitleFallback(project.meta?.title || 'Lyrics Remix');
  }, [project.meta?.titleLines, project.meta?.title]);

  const creatorName = useMemo(
    () => String(project.meta?.creatorBadge || project.meta?.artist || 'Lyrics Studio').trim(),
    [project.meta?.creatorBadge, project.meta?.artist],
  );
  const showVerified = project.meta?.verifiedBadge !== false;

  const commentHooks = useMemo<CommentHookCard[]>(() => {
    return Array.isArray(project.meta?.commentHooks) ? project.meta.commentHooks : [];
  }, [project.meta?.commentHooks]);

  const couplets = useMemo<LyricCoupletSpec[]>(() => {
    const mc = project.meta?.lyricCouplets;
    if (Array.isArray(mc) && mc.length) return mc;
    return buildCoupletsFallback(project);
  }, [project.meta?.lyricCouplets, project]);

  const introEndMs = useMemo(() => {
    if (!commentHooks.length) return 0;
    return Math.max(...commentHooks.map((h) => h.endMs)) + 160;
  }, [commentHooks]);

  const droplets = useMemo(() => {
    const seed = Number(project.meta?.fxConfig?.seed || 20261226);
    return Array.from({ length: 14 }, (_, i) => ({
      x0: 0.06 + hash01(seed, i * 13 + 1) * 0.72,
      y0: hash01(seed, i * 13 + 2),
      speed: 0.045 + hash01(seed, i * 13 + 3) * 0.075,
      rx: 0.0085 + hash01(seed, i * 13 + 4) * 0.0115,
      aspect: 1.25 + hash01(seed, i * 13 + 5) * 0.55,
      swayAmp: 0.004 + hash01(seed, i * 13 + 6) * 0.007,
      swayFreq: 0.7 + hash01(seed, i * 13 + 7) * 1.1,
      phase: hash01(seed, i * 13 + 8) * Math.PI * 2,
      refract: 1.26 + hash01(seed, i * 13 + 9) * 0.16,
    }));
  }, [project.meta?.fxConfig?.seed]);

  const timeMs = startOffsetMs + (frame / fps) * 1000;
  const tSec = timeMs / 1000;
  const bass = sampleEnv(project.beats?.bassEnvelope, project.beats?.fps || fps, timeMs);
  const mid = sampleEnv(project.beats?.midEnvelope, project.beats?.fps || fps, timeMs);
  const high = sampleEnv(project.beats?.highEnvelope, project.beats?.fps || fps, timeMs);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !assetsReady) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const W = width;
    const H = height;
    const waterY = Math.round(H * 0.805);
    const isPortrait = H > W;
    const scale = isPortrait ? W / 1080 : W / 1920;
    const coupletBandH = Math.round(H * 0.24);
    const coupletBandY = Math.round(H * 0.53);

    if (!buffersRef.current || buffersRef.current.upper.width !== W || buffersRef.current.upper.height !== H) {
      const mk = (cw: number, ch: number) => {
        const c = document.createElement('canvas');
        c.width = cw;
        c.height = ch;
        return c;
      };
      buffersRef.current = {
        upper: mk(W, H),
        coupletA: mk(W, coupletBandH),
        coupletB: mk(W, coupletBandH),
      };
    }

    const { upper, coupletA, coupletB } = buffersRef.current;
    const uctx = upper.getContext('2d')!;
    uctx.clearRect(0, 0, W, H);
    uctx.fillStyle = '#08020b';
    uctx.fillRect(0, 0, W, H);

    const activeHook = commentHooks.find((h) => timeMs >= h.startMs && timeMs <= h.endMs);
    const inIntro = introEndMs > 0 && timeMs < introEndMs;

    if (inIntro) {
      uctx.fillStyle = '#060208';
      uctx.fillRect(0, 0, W, H);
      if (activeHook) {
        drawCommentHookCard(uctx, activeHook, W, H, timeMs, waterY);
      }
    } else {
      const stageAlpha = introEndMs > 0 ? clamp01((timeMs - introEndMs) / 480) : 1;
      uctx.save();
      uctx.globalAlpha = stageAlpha;

      // 1) Right-side moody night portrait backdrop with slow Ken Burns breath & soft left/bottom feather
      const bgImg = backdropImgRef.current;
      if (bgImg && bgImg.naturalWidth > 0) {
        const breath = 1.0 + 0.015 * Math.sin(tSec * 0.34);
        const imgAspect = bgImg.naturalWidth / Math.max(1, bgImg.naturalHeight);
        const canvasAspect = W / Math.max(1, H);
        let dw = W * breath;
        let dh = H * breath;
        if (imgAspect > canvasAspect) {
          dw = dh * imgAspect;
        } else {
          dh = dw / imgAspect;
        }
        const dx = isPortrait ? (W - dw) * 0.65 : W - dw * 0.94;
        const dy = (H - dh) * 0.42;
        uctx.drawImage(bgImg, dx, dy, dw, dh);
      } else {
        drawProceduralNightBackdrop(uctx, W, H, waterY);
      }

      // Soft plum-black horizontal feather protecting left stack legibility
      const hFade = uctx.createLinearGradient(0, 0, W * (isPortrait ? 0.30 : 0.62), 0);
      hFade.addColorStop(0.0, 'rgba(8, 2, 11, 0.98)');
      hFade.addColorStop(0.68, 'rgba(8, 2, 11, 0.94)');
      hFade.addColorStop(1.0, 'rgba(8, 2, 11, 0.0)');
      uctx.fillStyle = hFade;
      uctx.fillRect(0, 0, W, waterY);

      // Soft bottom horizon fade into the water reflection line
      const vFade = uctx.createLinearGradient(0, waterY - Math.round(H * 0.085), 0, waterY + 4);
      vFade.addColorStop(0.0, 'rgba(8, 2, 11, 0.0)');
      vFade.addColorStop(1.0, 'rgba(6, 1, 9, 0.96)');
      uctx.fillStyle = vFade;
      uctx.fillRect(0, waterY - Math.round(H * 0.085), W, Math.round(H * 0.095));

      const stackCx = isPortrait ? Math.round(W * 0.50) : Math.round(W * 0.358);
      const maxStackW = isPortrait ? W * 0.88 : W * 0.56;

      // 2) Top neon magenta ceiling halo pulsing gently with bass
      const haloR = W * (isPortrait ? 0.52 : 0.32);
      const halo = uctx.createRadialGradient(stackCx, H * 0.13, 10, stackCx, H * 0.13, haloR);
      halo.addColorStop(0.0, `rgba(225, 22, 148, ${(0.36 + bass * 0.14).toFixed(3)})`);
      halo.addColorStop(0.50, `rgba(120, 10, 82, ${(0.20 + bass * 0.08).toFixed(3)})`);
      halo.addColorStop(1.0, 'rgba(8, 2, 11, 0.0)');
      uctx.fillStyle = halo;
      uctx.fillRect(0, 0, W, waterY * 0.72);

      // 3) Stacked Neon Pink Rounded Display Title (`Calistoga`)
      uctx.save();
      uctx.textAlign = 'center';
      uctx.textBaseline = 'middle';
      const titleYPositions = titleLines.length >= 2 ? [H * 0.106, H * 0.224] : [H * 0.165];
      titleLines.slice(0, 2).forEach((tLine, idx) => {
        let fs = Math.round((idx === 0 ? 88 : 92) * scale * (isPortrait ? 1.0 : 1.0));
        uctx.font = `400 ${fs}px "LCSCalistoga", "DejaVu Serif", Georgia, serif`;
        while (fs > 36 && uctx.measureText(tLine).width > maxStackW) {
          fs -= 3;
          uctx.font = `400 ${fs}px "LCSCalistoga", "DejaVu Serif", Georgia, serif`;
        }
        const ty = titleYPositions[idx];
        // Outer magenta bloom pass
        uctx.shadowColor = '#e619a1';
        uctx.shadowBlur = Math.round((34 + bass * 18) * scale);
        uctx.fillStyle = '#ff66d4';
        uctx.fillText(tLine, stackCx, ty);

        // Inner pink-to-cream vertical gradient pass
        uctx.shadowColor = '#ff38b8';
        uctx.shadowBlur = Math.round(11 * scale);
        const tg = uctx.createLinearGradient(0, ty - fs * 0.48, 0, ty + fs * 0.48);
        tg.addColorStop(0.0, '#ffb8ea');
        tg.addColorStop(0.46, '#ffeaf6');
        tg.addColorStop(1.0, '#ff86db');
        uctx.fillStyle = tg;
        uctx.fillText(tLine, stackCx, ty);
      });
      uctx.restore();

      // 4) Cursive Creator Signature + Blue Verified Checkmark Badge (`Dancing Script`)
      const badgeY = Math.round(H * 0.326);
      const sigFont = Math.round(44 * scale);
      uctx.save();
      uctx.font = `700 ${sigFont}px "LCSDancingScript", Georgia, cursive`;
      uctx.textBaseline = 'middle';
      uctx.textAlign = 'left';
      const sigW = uctx.measureText(creatorName).width;
      const badgeR = Math.round(18 * scale);
      const gap = Math.round(18 * scale);
      const totalSigW = showVerified ? sigW + gap + badgeR * 2 : sigW;
      const sigX = stackCx - totalSigW * 0.5;
      uctx.shadowColor = 'rgba(255, 110, 210, 0.55)';
      uctx.shadowBlur = Math.round(12 * scale);
      uctx.fillStyle = '#f8eaf4';
      uctx.fillText(creatorName, sigX, badgeY);

      if (showVerified) {
        const bx = sigX + sigW + gap + badgeR;
        const by = badgeY + Math.round(1 * scale);
        uctx.shadowColor = 'rgba(59, 130, 246, 0.85)';
        uctx.shadowBlur = Math.round(14 * scale);
        uctx.fillStyle = '#3b82f6';
        uctx.beginPath();
        uctx.arc(bx, by, badgeR, 0, Math.PI * 2);
        uctx.fill();
        uctx.shadowBlur = 0;
        uctx.strokeStyle = '#ffffff';
        uctx.lineWidth = Math.max(2.2, 4.2 * scale);
        uctx.lineCap = 'round';
        uctx.lineJoin = 'round';
        uctx.beginPath();
        uctx.moveTo(bx - badgeR * 0.38, by + badgeR * 0.04);
        uctx.lineTo(bx - badgeR * 0.08, by + badgeR * 0.34);
        uctx.lineTo(bx + badgeR * 0.42, by - badgeR * 0.28);
        uctx.stroke();
      }
      uctx.restore();

      // 5) 5-Bar Minimalist Rounded White Pill Audio Equalizer
      const eqCy = Math.round(H * 0.462);
      const barW = Math.max(4, Math.round(9 * scale));
      const barGap = Math.max(6, Math.round(12 * scale));
      const nBars = 5;
      const eqTotalW = nBars * barW + (nBars - 1) * barGap;
      const eqX0 = stackCx - eqTotalW * 0.5;
      const bands = [high * 0.8 + mid * 0.2, mid * 0.7 + bass * 0.3, bass, mid * 0.8 + bass * 0.2, high * 0.75 + mid * 0.25];
      uctx.save();
      uctx.shadowColor = 'rgba(255, 220, 248, 0.65)';
      uctx.shadowBlur = Math.round(10 * scale);
      uctx.fillStyle = '#fff9fd';
      for (let i = 0; i < nBars; i++) {
        const wave = 0.62 + 0.38 * Math.sin(tSec * (5.2 + i * 0.9) + i * 1.45);
        const amp = Math.max(0.18, Math.min(1.0, (i === 2 ? 0.50 : 0.32) + bands[i] * 0.68 * wave));
        const bh = Math.round((24 + amp * 68) * scale);
        drawRoundedRectPath(uctx, eqX0 + i * (barW + barGap), eqCy - bh * 0.5, barW, bh, barW * 0.5);
        uctx.fill();
      }
      uctx.restore();

      // 6) 2-Line Couplet Lyrics with Soft-Window Left-to-Right Cross-Wipe
      const lyricY1 = Math.round(H * 0.606) - coupletBandY;
      const lyricY2 = Math.round(H * 0.674) - coupletBandY;
      const lyricFont = Math.round(48 * scale);
      const halfTransMs = 660;

      // Determine active couplet pair & smooth cross-wipe window
      let curIdx = -1;
      for (let i = 0; i < couplets.length; i++) {
        if (timeMs >= couplets[i].startMs - halfTransMs) curIdx = i;
        else break;
      }
      if (curIdx >= 0 && couplets[curIdx]) {
        const cCur = couplets[curIdx];
        const cPrev = curIdx > 0 ? couplets[curIdx - 1] : null;
        const cNext = curIdx + 1 < couplets.length ? couplets[curIdx + 1] : null;
        const wipeL = Math.round(stackCx - maxStackW * 0.54);
        const wipeR = Math.round(stackCx + maxStackW * 0.54);
        const spanW = Math.max(120, wipeR - wipeL);

        const drawMaskedCouplet = (
          buf: HTMLCanvasElement,
          spec: LyricCoupletSpec,
          mode: 'full' | 'in' | 'out',
          prog: number,
        ) => {
          const bctx = buf.getContext('2d')!;
          bctx.clearRect(0, 0, W, coupletBandH);
          drawCoupletText(bctx, spec, stackCx, lyricY1, lyricY2, maxStackW, lyricFont);
          if (mode === 'full') {
            uctx.drawImage(buf, 0, coupletBandY);
            return;
          }
          bctx.save();
          bctx.globalCompositeOperation = 'destination-in';
          const feather = spanW * 0.24;
          if (mode === 'out') {
            // Erase smoothly left -> right
            const edge = wipeL - feather * 0.5 + prog * (spanW + feather * 1.4);
            const g = bctx.createLinearGradient(edge - feather, 0, edge, 0);
            g.addColorStop(0.0, 'rgba(0,0,0,0)');
            g.addColorStop(1.0, 'rgba(0,0,0,1)');
            bctx.fillStyle = g;
            bctx.fillRect(0, 0, W, coupletBandH);
          } else {
            // Reveal smoothly left -> right
            const edge = wipeL - feather * 0.4 + prog * (spanW + feather * 1.4);
            const g = bctx.createLinearGradient(edge - feather, 0, edge, 0);
            g.addColorStop(0.0, 'rgba(0,0,0,1)');
            g.addColorStop(1.0, 'rgba(0,0,0,0)');
            bctx.fillStyle = g;
            bctx.fillRect(0, 0, W, coupletBandH);
          }
          bctx.restore();
          uctx.drawImage(buf, 0, coupletBandY);
        };

        const bStart = cCur.startMs - halfTransMs;
        const bEnd = cCur.startMs + halfTransMs;
        const outEnd = (cNext ? cNext.startMs : cCur.endMs) + halfTransMs;
        if (timeMs >= bStart && timeMs <= bEnd) {
          const p = clamp01((timeMs - bStart) / Math.max(200, bEnd - bStart));
          if (cPrev) {
            drawMaskedCouplet(coupletA, cPrev, 'out', clamp01(p * 1.18));
          }
          const inP = clamp01((p - 0.14) / 0.86);
          if (inP > 0.01) {
            drawMaskedCouplet(coupletB, cCur, 'in', inP);
          }
        } else if (!cNext && timeMs > cCur.endMs - 260) {
          const fadeTail = clamp01((outEnd - timeMs) / 420);
          uctx.save();
          uctx.globalAlpha *= fadeTail;
          drawMaskedCouplet(coupletB, cCur, 'full', 1);
          uctx.restore();
        } else {
          drawMaskedCouplet(coupletB, cCur, 'full', 1);
        }
      }

      uctx.restore();
    }

    // Blit upper scene onto main canvas
    ctx.clearRect(0, 0, W, H);
    ctx.drawImage(upper, 0, 0);

    // 7) Real-Time Rippling Water-Lake Reflection Plane (y = waterY -> H)
    const waterH = Math.max(1, H - waterY);
    const wBase = ctx.createLinearGradient(0, waterY, 0, H);
    wBase.addColorStop(0.0, '#07020a');
    wBase.addColorStop(0.45, '#040106');
    wBase.addColorStop(1.0, '#010002');
    ctx.fillStyle = wBase;
    ctx.fillRect(0, waterY, W, waterH);

    for (let y = waterY; y < H; y++) {
      const d = (y - waterY) / waterH;
      const srcY = Math.max(
        0,
        Math.min(waterY - 2, waterY - (y - waterY) * 1.34 + 2.5 * Math.sin(26 * d - tSec * 5.2)),
      );
      const dx =
        (3.2 + 19.0 * d) *
        (0.62 * Math.sin(17.5 / (d + 0.13) - tSec * 4.2) +
          0.38 * Math.sin(34.0 * d - tSec * 6.8 + 1.4));
      const crest = 0.5 + 0.5 * Math.sin(28 * d - tSec * 5.6);
      const rowAlpha = Math.pow(1 - d * 0.92, 1.15) * (0.46 + 0.24 * crest);
      ctx.globalAlpha = rowAlpha;
      ctx.drawImage(upper, 0, srcY, W, 2, dx, y, W, 1);
    }
    ctx.globalAlpha = 1;

    // Subtle shimmering horizon crest line
    const hGlow = ctx.createLinearGradient(0, waterY - 2, 0, waterY + 6);
    hGlow.addColorStop(0.0, 'rgba(255, 190, 235, 0)');
    hGlow.addColorStop(0.4, `rgba(255, 190, 235, ${(0.12 + bass * 0.08).toFixed(3)})`);
    hGlow.addColorStop(1.0, 'rgba(255, 190, 235, 0)');
    ctx.fillStyle = hGlow;
    ctx.fillRect(0, waterY - 2, W, 8);

    // 8) Refractive Falling Lens Water Droplets (magnify underlying pixels smoothly)
    if (!inIntro) {
      for (let i = 0; i < droplets.length; i++) {
        const dr = droplets[i];
        const py = ((dr.y0 + tSec * dr.speed) % 1.08) - 0.04;
        const cy = py * (waterY - 12);
        if (cy < -30 || cy > waterY - 8) continue;
        const cx = (dr.x0 + dr.swayAmp * Math.sin(tSec * dr.swayFreq + dr.phase)) * W;
        const rx = dr.rx * Math.min(W, H * 1.15);
        const ry = rx * dr.aspect;
        const edgeFade = Math.min(clamp01((cy + 15) / 55), clamp01((waterY - cy) / 55));
        if (edgeFade <= 0.05) continue;

        ctx.save();
        ctx.globalAlpha = 0.82 * edgeFade;
        ctx.beginPath();
        ctx.moveTo(cx, cy - ry * 1.15);
        ctx.bezierCurveTo(cx + rx * 1.05, cy - ry * 0.25, cx + rx * 1.05, cy + ry * 0.95, cx, cy + ry);
        ctx.bezierCurveTo(cx - rx * 1.05, cy + ry * 0.95, cx - rx * 1.05, cy - ry * 0.25, cx, cy - ry * 1.15);
        ctx.closePath();
        ctx.clip();

        // Optical magnification inside teardrop
        const sw = (rx * 2) / dr.refract;
        const sh = (ry * 2) / dr.refract;
        ctx.drawImage(upper, cx - sw * 0.5, cy - sh * 0.5 + ry * 0.12, sw, sh, cx - rx * 1.1, cy - ry * 1.15, rx * 2.2, ry * 2.2);

        // Specular crescent highlight
        const spec = ctx.createRadialGradient(cx - rx * 0.30, cy - ry * 0.26, 0.5, cx, cy, ry * 1.05);
        spec.addColorStop(0.0, 'rgba(255, 255, 255, 0.42)');
        spec.addColorStop(0.28, 'rgba(255, 210, 244, 0.10)');
        spec.addColorStop(0.75, 'rgba(18, 4, 24, 0.16)');
        spec.addColorStop(1.0, 'rgba(255, 195, 238, 0.36)');
        ctx.fillStyle = spec;
        ctx.fillRect(cx - rx * 1.2, cy - ry * 1.3, rx * 2.4, ry * 2.6);
        ctx.restore();
      }
    }

    // 9) Smooth Multi-Frame VHS Horizontal Slice Glitches (115ms = ~7 frames @ 60fps -> 0 ephemeral flashes!)
    const glitchPeriodMs = 3250;
    const glitchDurMs = 120;
    const gSlot = Math.floor(timeMs / glitchPeriodMs);
    const gOff = timeMs - gSlot * glitchPeriodMs;
    if (gOff >= 0 && gOff <= glitchDurMs && gSlot > 0) {
      const env = Math.sin((gOff / glitchDurMs) * Math.PI);
      const bands = [
        {
          y: Math.round(H * (0.10 + hash01(gSlot, 7) * 0.62)),
          h: Math.round((4 + hash01(gSlot, 11) * 5) * scale),
          dx: (hash01(gSlot, 13) > 0.5 ? 1 : -1) * (10 + hash01(gSlot, 17) * 14) * scale * env,
        },
        {
          y: Math.round(H * (0.18 + hash01(gSlot, 19) * 0.55)),
          h: Math.round((3 + hash01(gSlot, 23) * 4) * scale),
          dx: (hash01(gSlot, 29) > 0.5 ? 1 : -1) * (8 + hash01(gSlot, 31) * 10) * scale * env,
        },
      ];
      for (const b of bands) {
        if (b.y + b.h >= waterY || b.h <= 0) continue;
        ctx.drawImage(upper, 0, b.y, W, b.h, b.dx, b.y, W, b.h);
        ctx.fillStyle = `rgba(255, 195, 240, ${(0.09 * env).toFixed(3)})`;
        ctx.fillRect(0, b.y, W, Math.max(1, Math.round(b.h * 0.35)));
      }
    }

    // Subtle global intro/outro fade
    const durMs = project.meta?.durationMs || 30000;
    const endFade = clamp01((durMs - timeMs) / 520);
    if (endFade < 0.999) {
      ctx.fillStyle = `rgba(0, 0, 0, ${(1 - endFade).toFixed(3)})`;
      ctx.fillRect(0, 0, W, H);
    }
  }, [assetsReady, width, height, fps, timeMs, tSec, bass, mid, high, project, titleLines, creatorName, showVerified, commentHooks, couplets, introEndMs, droplets]);

  return (
    <AbsoluteFill style={{ backgroundColor: '#060208', overflow: 'hidden' }}>
      {includeAudio && audioUrl ? <Audio src={audioUrl} /> : null}
      <canvas
        ref={canvasRef}
        width={width}
        height={height}
        style={{ display: 'block', width: '100%', height: '100%' }}
      />
    </AbsoluteFill>
  );
};
