import React, { useEffect, useRef } from 'react';
import type { BackdropMode, FxEvent } from '../types';
import { getActiveEventAmp, hash01 } from './fxDirector';

interface BackdropCanvasProps {
  width: number;
  height: number;
  timeMs: number;
  bass: number;
  mid: number;
  high: number;
  mode: BackdropMode;
  accentColor: string;
  focusWord: string;
  lineNumber: number;
  intensity: number;
  particles: number;
  seed: number;
  preset: string;
  events: FxEvent[];
  activeLyricWords: string[];
  activeLineProgress: number;
  isKime: boolean;
}

function hexToRgba(hex: string, alpha: number): string {
  const clean = hex.replace('#', '');
  const full = clean.length === 3 ? clean.split('').map((c) => c + c).join('') : clean;
  const n = parseInt(full, 16);
  if (Number.isNaN(n)) return `rgba(125,207,255,${alpha.toFixed(3)})`;
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${Math.max(0, Math.min(1, alpha)).toFixed(3)})`;
}

/**
 * Multi-mode animated backdrop using JIZURA's drawLow (1/4-res offscreen canvas) technique
 * so soft aurora/mesh lights stay ultra-fast on CPU headless Chrome.
 */
export const BackdropCanvas: React.FC<BackdropCanvasProps> = ({
  width,
  height,
  timeMs,
  bass,
  mid,
  high,
  mode,
  accentColor,
  focusWord,
  lineNumber,
  intensity,
  particles,
  seed,
  preset,
  events,
  activeLyricWords,
  activeLineProgress,
  isKime,
}) => {
  const mainRef = useRef<HTMLCanvasElement>(null);
  const lowRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const cv = mainRef.current;
    if (!cv) return;
    const ctx = cv.getContext('2d');
    if (!ctx) return;

    const isCyber = preset === 'cyberpunk-terminal';
    const isHologram = preset === 'hologram-hud';
    const isKinetic = preset === 'jizura-kinetic-hybrid';
    const t = timeMs / 1000;
    const k = Math.max(0, Math.min(1, intensity));

    // Reuse 1/4 resolution offscreen buffer for soft lights (JIZURA drawLow)
    const lw = Math.max(32, Math.round(width / 4));
    const lh = Math.max(32, Math.round(height / 4));
    if (!lowRef.current) {
      lowRef.current = document.createElement('canvas');
    }
    if (lowRef.current.width !== lw || lowRef.current.height !== lh) {
      lowRef.current.width = lw;
      lowRef.current.height = lh;
    }
    const lx = lowRef.current.getContext('2d');

    ctx.clearRect(0, 0, width, height);

    // 1) Low-res atmospheric light pass (aurora / mesh / duotone)
    if (lx && k > 0.04) {
      lx.clearRect(0, 0, lw, lh);
      const sx = lw / width;
      const sy = lh / height;
      const secondary = isCyber ? '#ff2e97' : isHologram ? '#ff6b4a' : isKinetic ? '#ffd580' : '#ff9ee3';
      const primary = isHologram ? '#38f8ff' : isCyber ? '#00f6ff' : accentColor;

      if (mode === 'aurora' || mode === 'nebula-bokeh') {
        const curtains = 3;
        for (let r = 0; r < curtains; r++) {
          const col = r % 2 === 0 ? primary : secondary;
          const baseY = lh * (0.28 + r * 0.14);
          const dir = r % 2 === 0 ? 1 : -1;
          const grad = lx.createLinearGradient(0, baseY - lh * 0.25, 0, baseY + lh * 0.22);
          grad.addColorStop(0, hexToRgba(col, 0));
          grad.addColorStop(0.52, hexToRgba(col, (0.14 + bass * 0.13) * k));
          grad.addColorStop(0.86, hexToRgba(col, (0.24 + mid * 0.14) * k));
          grad.addColorStop(1, hexToRgba(col, 0));
          lx.fillStyle = grad;
          lx.beginPath();
          lx.moveTo(0, baseY + lh * 0.24);
          const steps = 18;
          for (let i = 0; i <= steps; i++) {
            const u = i / steps;
            const x = u * lw;
            const wave =
              Math.sin(u * Math.PI * 2.2 + t * (0.65 + r * 0.18) * dir + seed * 0.01 + r) * lh * 0.065 +
              Math.sin(u * Math.PI * 4.7 - t * 0.45 * dir) * lh * 0.025;
            lx.lineTo(x, baseY + wave - lh * (0.14 + bass * 0.06));
          }
          lx.lineTo(lw, baseY + lh * 0.24);
          lx.closePath();
          lx.fill();
        }
      }

      if (mode === 'mesh' || mode === 'duotone' || isKinetic) {
        const orbs = 4;
        const orbCols = [primary, secondary, isHologram ? '#1d4ed8' : '#7c3aed', '#0ea5e9'];
        for (let i = 0; i < orbs; i++) {
          const ox = lw * (0.5 + 0.38 * Math.sin(t * (0.28 + i * 0.09) + hash01(seed, i, 3) * 6.28));
          const oy = lh * (0.48 + 0.34 * Math.cos(t * (0.24 + i * 0.08) + hash01(seed, i, 9) * 6.28));
          const rr = Math.max(lw, lh) * (0.34 + 0.14 * hash01(seed, i, 15)) * (1 + bass * 0.14);
          const g = lx.createRadialGradient(ox, oy, 0, ox, oy, rr);
          g.addColorStop(0, hexToRgba(orbCols[i % orbCols.length], (0.20 + bass * 0.12) * k));
          g.addColorStop(0.55, hexToRgba(orbCols[i % orbCols.length], 0.07 * k));
          g.addColorStop(1, 'rgba(0,0,0,0)');
          lx.fillStyle = g;
          lx.fillRect(0, 0, lw, lh);
        }
      }

      if (mode === 'duotone') {
        lx.save();
        lx.translate(lw * 0.5, lh * 0.48);
        lx.rotate(t * 0.16 + seed * 0.001);
        const sweep = lx.createLinearGradient(-lw, 0, lw, 0);
        sweep.addColorStop(0, 'rgba(0,0,0,0)');
        sweep.addColorStop(0.46, hexToRgba(primary, 0.16 * k * (0.8 + bass * 0.4)));
        sweep.addColorStop(0.54, hexToRgba(secondary, 0.14 * k * (0.8 + mid * 0.4)));
        sweep.addColorStop(1, 'rgba(0,0,0,0)');
        lx.fillStyle = sweep;
        lx.fillRect(-lw * 1.2, -lh * 1.2, lw * 2.4, lh * 2.4);
        lx.restore();
      }

      // Flash lift on impact events
      const flash = getActiveEventAmp(events, 'bloomFlash', timeMs);
      if (flash.active) {
        const fa = Math.pow(1 - flash.progress, 1.8) * flash.amp * 0.28;
        const fg = lx.createRadialGradient(lw * 0.52, lh * 0.52, 0, lw * 0.52, lh * 0.52, Math.max(lw, lh) * 0.65);
        fg.addColorStop(0, hexToRgba(isKime ? '#ff4d6d' : primary, fa));
        fg.addColorStop(1, 'rgba(0,0,0,0)');
        lx.fillStyle = fg;
        lx.fillRect(0, 0, lw, lh);
      }

      ctx.save();
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(lowRef.current, 0, 0, lw, lh, 0, 0, width, height);
      ctx.restore();
      void sx;
      void sy;
    }

    // 2) Sharp perspective dot grid + Hologram projector rings (JIZURA + lemo-opuscar hologram-hud)
    if ((mode === 'grid-rings' || isHologram || isCyber) && k > 0.08) {
      const cx = width * 0.5;
      const horizonY = height * 0.42;
      const floorCol = isHologram ? '#38f8ff' : isCyber ? '#00f6ff' : accentColor;

      ctx.save();
      ctx.strokeStyle = hexToRgba(floorCol, (isHologram ? 0.22 : 0.13) * k);
      ctx.lineWidth = 1.5;

      // Converging radial grid rays on floor plane
      const rays = 14;
      const scroll = (t * 0.45) % 1;
      for (let i = -rays / 2; i <= rays / 2; i++) {
        const spread = i / (rays / 2);
        ctx.beginPath();
        ctx.moveTo(cx + spread * width * 0.16, horizonY);
        ctx.lineTo(cx + spread * width * 1.45, height * 1.05);
        ctx.stroke();
      }
      // Horizontal depth lines scrolling forward
      for (let r = 0; r < 11; r++) {
        const d = (r + scroll) / 11;
        const y = horizonY + Math.pow(d, 2.15) * (height * 0.65);
        ctx.globalAlpha = d * 0.85;
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(width, y);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;

      // Rotating concentric projector pad rings (hologram-hud)
      if (isHologram || mode === 'grid-rings') {
        const padCy = height * 0.56;
        ctx.translate(cx, padCy);
        ctx.scale(1, 0.34);
        const baseR = Math.min(width, height) * (isHologram ? 0.42 : 0.36) * (1 + bass * 0.04);
        for (let ring = 0; ring < 3; ring++) {
          const R = baseR * (0.68 + ring * 0.26);
          ctx.save();
          ctx.rotate(t * (ring % 2 === 0 ? 0.35 : -0.25) + ring);
          ctx.strokeStyle = hexToRgba(ring === 1 && isKime ? '#ff6b4a' : floorCol, (0.28 - ring * 0.05) * k);
          ctx.lineWidth = ring === 0 ? 3 : 2;
          ctx.setLineDash(ring === 1 ? [18, 16] : ring === 2 ? [4, 14] : []);
          ctx.beginPath();
          ctx.arc(0, 0, R, 0, Math.PI * 2);
          ctx.stroke();
          ctx.restore();
        }
      }
      ctx.restore();
    }

    // 3) JIZURA Giant Kinetic Background Watermark (Oversized line number + emotional keyword)
    if (k > 0.14) {
      ctx.save();
      const wmAlpha = (isKinetic ? 0.19 : 0.13) * k * (0.88 + bass * 0.42);
      const wmColor = isKime ? '#ff4d6d' : isHologram ? '#38f8ff' : accentColor;

      // Oversized line counter
      const numStr = String(Math.max(1, lineNumber)).padStart(2, '0');
      ctx.font = `800 ${Math.round(Math.min(width, height) * 0.50)}px 'JetBrains Mono', monospace`;
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      ctx.strokeStyle = hexToRgba(wmColor, wmAlpha * 1.15);
      ctx.lineWidth = 3;
      const driftX = Math.sin(t * 0.45) * 24;
      ctx.strokeText(numStr, width * 0.96 + driftX, height * 0.27);

      const wordFade = Math.max(0, Math.min(1, activeLineProgress * 6));

      // Focus keyword watermark (positioned clearly inside lower focal plane above heavy vignette)
      if (focusWord && wordFade > 0.01) {
        const wordsFont = Math.round(Math.min(width, height) * (isKinetic ? 0.135 : 0.115) * (1 + bass * 0.05));
        ctx.font = `900 ${wordsFont}px 'JetBrains Mono', sans-serif`;
        ctx.textAlign = 'center';
        ctx.fillStyle = hexToRgba(wmColor, wmAlpha * wordFade * (isKinetic ? 1.15 : 0.72));
        ctx.fillText(focusWord, width * 0.5 - driftX * 0.8, height * 0.735);
        ctx.strokeStyle = hexToRgba('#eef2ff', wmAlpha * wordFade * 0.85);
        ctx.lineWidth = 2.5;
        ctx.strokeText(focusWord, width * 0.5 - driftX * 0.8, height * 0.735);
      }

      // JIZURA Kinetic Hybrid diagonal accent bars & active word slam behind code
      if (isKinetic) {
        ctx.save();
        ctx.translate(width * 0.5, height * 0.28);
        ctx.rotate(-0.18);
        ctx.fillStyle = hexToRgba(wmColor, (0.09 + bass * 0.08) * k);
        ctx.fillRect(-width * 0.75, -24, width * 1.5, 16);
        ctx.fillStyle = hexToRgba('#ffd580', (0.07 + mid * 0.06) * k);
        ctx.fillRect(-width * 0.75, 16, width * 1.5, 6);
        ctx.restore();

        if (activeLyricWords.length > 0 && wordFade > 0.01) {
          const wIdx = Math.min(activeLyricWords.length - 1, Math.floor(activeLineProgress * activeLyricWords.length));
          const slammedWord = activeLyricWords[wIdx].toUpperCase();
          const localP = (activeLineProgress * activeLyricWords.length) % 1;
          const slamScale = 1 + Math.exp(-localP * 6) * 0.28;
          ctx.save();
          ctx.translate(width * 0.5, height * 0.27);
          ctx.scale(slamScale, slamScale);
          ctx.font = `900 ${Math.round(Math.min(width, height) * 0.145)}px 'JetBrains Mono', sans-serif`;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillStyle = hexToRgba(wmColor, 0.16 * wordFade * (1 - localP * 0.25));
          ctx.fillText(slammedWord, 0, 0);
          ctx.restore();
        }
      }
      ctx.restore();
    }

    // 4) Depth-sorted floating Bokeh & Ambient Starlight Particles
    if (particles > 0.05) {
      const count = Math.round((isKinetic ? 34 : 26) * particles);
      ctx.save();
      for (let i = 0; i < count; i++) {
        const speed = 0.025 + hash01(seed, i, 1) * 0.065;
        const xBase = hash01(seed, i, 2);
        const yBase = hash01(seed, i, 3);
        const px = ((xBase + Math.sin(t * 0.35 + i * 1.7) * 0.04 + 1) % 1) * width;
        const py = ((yBase - t * speed) % 1 + 1) % 1 * height;
        const depth = hash01(seed, i, 4);
        const r = (depth > 0.72 ? 12 + depth * 22 : 2.2 + depth * 5.5) * (1 + bass * 0.28);
        const twinkle = 0.45 + 0.55 * Math.sin(t * (2.2 + depth * 3.0) + i * 2.1);
        const alpha = (depth > 0.72 ? 0.08 : 0.36) * twinkle * particles * (0.75 + high * 0.55);
        const col = i % 3 === 0 ? accentColor : i % 3 === 1 ? (isHologram ? '#38f8ff' : '#ff9ee3') : '#eef2ff';

        ctx.fillStyle = hexToRgba(col, alpha);
        ctx.beginPath();
        ctx.arc(px, py, r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }
  }, [width, height, timeMs, bass, mid, high, mode, accentColor, focusWord, lineNumber, intensity, particles, seed, preset, events, activeLyricWords, activeLineProgress, isKime]);

  return (
    <canvas
      ref={mainRef}
      width={width}
      height={height}
      style={{
        position: 'absolute',
        inset: 0,
        width: '100%',
        height: '100%',
        pointerEvents: 'none',
        zIndex: 1,
      }}
    />
  );
};
