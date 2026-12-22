import React, { useEffect, useRef } from 'react';
import type { CodeLine, FxEvent, FxHudMode, InterludeSpan } from '../types';
import { getActiveEventAmp, hash01 } from './fxDirector';

interface ForegroundFxCanvasProps {
  width: number;
  height: number;
  timeMs: number;
  durationMs: number;
  bass: number;
  mid: number;
  high: number;
  bpm: number;
  title: string;
  artist: string;
  lineIndex: number;
  totalLines: number;
  caretScreenX: number;
  caretScreenY: number;
  isTyping: boolean;
  isKime: boolean;
  accentColor: string;
  hudMode: FxHudMode;
  particles: number;
  glitchAmount: number;
  koma: number;
  seed: number;
  preset: string;
  events: FxEvent[];
  interludes: InterludeSpan[];
  lyricPill: boolean;
  activeLine: CodeLine | undefined;
}

function fmtClock(ms: number): string {
  const s = Math.max(0, ms / 1000);
  const m = Math.floor(s / 60);
  const r = s - m * 60;
  return `${String(m).padStart(2, '0')}:${r.toFixed(2).padStart(5, '0')}`;
}

function hexRgba(hex: string, a: number): string {
  const c = hex.replace('#', '');
  const f = c.length === 3 ? c.split('').map((x) => x + x).join('') : c;
  const n = parseInt(f, 16);
  if (Number.isNaN(n)) return `rgba(125,207,255,${a.toFixed(3)})`;
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${Math.max(0, Math.min(1, a)).toFixed(3)})`;
}

export const ForegroundFxCanvas: React.FC<ForegroundFxCanvasProps> = ({
  width,
  height,
  timeMs,
  durationMs,
  bass,
  mid,
  high,
  bpm,
  title,
  artist,
  lineIndex,
  totalLines,
  caretScreenX,
  caretScreenY,
  isTyping,
  isKime,
  accentColor,
  hudMode,
  particles,
  glitchAmount,
  koma,
  seed,
  preset,
  events,
  interludes,
  lyricPill,
  activeLine,
}) => {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    const ctx = cv.getContext('2d');
    if (!ctx) return;

    ctx.clearRect(0, 0, width, height);
    const isPortrait = height > width;
    const isCyber = preset === 'cyberpunk-terminal';
    const isHologram = preset === 'hologram-hud';
    const stepMs = koma > 0 ? 1000 / koma : 1000 / 24;
    const step = Math.floor(timeMs / stepMs);
    const primary = isHologram ? '#38f8ff' : isCyber ? '#00f6ff' : isKime ? '#ff4d6d' : accentColor;

    // 1) Keystroke sparks are rendered inside the exact 3D-transformed caret space (CaretSparksLocal)
    void isTyping;

    // 2) Expanding Impact Ring on Reflection Plane (lemo-opuscar desktop-flythrough)
    const ring = getActiveEventAmp(events, 'impactRing', timeMs);
    if (ring.active && particles > 0.05) {
      const e = 1 - Math.pow(1 - ring.progress, 3);
      const rx = 40 + e * width * 0.42 * ring.amp;
      const ry = 12 + e * 96 * ring.amp;
      ctx.save();
      ctx.translate(width * 0.52, height * 0.62);
      ctx.strokeStyle = hexRgba(isKime ? '#ff4d6d' : primary, (1 - ring.progress) * 0.55 * particles);
      ctx.lineWidth = Math.max(1.5, (1 - ring.progress) * 5);
      ctx.beginPath();
      ctx.ellipse(0, 0, rx, ry, 0.075, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }

    // 3) Anamorphic Optical Flare across Caret on Kime Hits (JIZURA fxB)
    const flare = getActiveEventAmp(events, 'anamorphicFlare', timeMs);
    if (flare.active) {
      const fa = Math.sin(Math.PI * flare.progress) * flare.amp * 0.72;
      const fw = width * (0.45 + 0.55 * flare.progress);
      ctx.save();
      const fg = ctx.createLinearGradient(caretScreenX - fw * 0.5, caretScreenY, caretScreenX + fw * 0.5, caretScreenY);
      fg.addColorStop(0, 'rgba(0,0,0,0)');
      fg.addColorStop(0.38, hexRgba('#38f8ff', fa * 0.55));
      fg.addColorStop(0.5, hexRgba('#ffffff', fa));
      fg.addColorStop(0.62, hexRgba('#ff4d6d', fa * 0.55));
      fg.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = fg;
      ctx.fillRect(caretScreenX - fw * 0.5, caretScreenY - 5, fw, 10);
      ctx.restore();
    }

    // 4) Short Slice Glitch & Chromatic Bars (3-5 frames at 24Hz, JIZURA 09_render.js)
    const glitch = getActiveEventAmp(events, 'sliceGlitch', timeMs);
    if (glitch.active && glitchAmount > 0.08) {
      const ga = glitch.amp * glitchAmount * (1 - glitch.progress * 0.55);
      const bars = 6 + Math.floor(hash01(seed, step, 99) * 5);
      ctx.save();
      for (let i = 0; i < bars; i++) {
        const y = hash01(seed + step, i, 21) * height;
        const h = 4 + hash01(seed + step, i, 22) * 34;
        const w = width * (0.18 + hash01(seed + step, i, 23) * 0.68);
        const x = hash01(seed + step, i, 24) * (width - w);
        ctx.fillStyle = i % 2 === 0
          ? hexRgba('#00f6ff', 0.16 * ga)
          : hexRgba('#ff2e97', 0.18 * ga);
        ctx.fillRect(x, y, w, h);
        // crisp bright scanline core
        ctx.fillStyle = hexRgba('#ffffff', 0.28 * ga);
        ctx.fillRect(x, y + h * 0.45, w, 2);
      }
      ctx.restore();
    }

    // 5) Brief Bloom Flash Wash on Drop / Kime
    const bloom = getActiveEventAmp(events, 'bloomFlash', timeMs);
    if (bloom.active) {
      const ba = Math.pow(1 - bloom.progress, 2.2) * bloom.amp * 0.24;
      ctx.save();
      ctx.fillStyle = hexRgba(isKime ? '#ff8fa3' : '#e0f2fe', ba);
      ctx.fillRect(0, 0, width, height);
      ctx.restore();
    }

    // 6) Safe-Zone Viewfinder HUD (AIEVv2 safe margins: top >= 10%, bottom >= 17% on 9:16)
    if (hudMode !== 'off') {
      const mx = Math.round(width * 0.068);
      const topY = isPortrait ? Math.round(height * 0.105) : 48;
      const botY = isPortrait ? Math.round(height * 0.825) : height - 48;
      const arm = Math.round(Math.min(width, height) * 0.032);
      const fs = Math.round(Math.min(width, height) * 0.0195);
      const hudCol = 'rgba(205, 220, 250, 0.56)';

      ctx.save();
      // Corner L-brackets
      ctx.strokeStyle = hexRgba(primary, 0.42);
      ctx.lineWidth = 2.2;
      const corners = [
        [[mx, topY + arm], [mx, topY], [mx + arm, topY]],
        [[width - mx - arm, topY], [width - mx, topY], [width - mx, topY + arm]],
        [[mx, botY - arm], [mx, botY], [mx + arm, botY]],
        [[width - mx - arm, botY], [width - mx, botY], [width - mx, botY - arm]],
      ];
      for (const pts of corners) {
        ctx.beginPath();
        ctx.moveTo(pts[0][0], pts[0][1]);
        ctx.lineTo(pts[1][0], pts[1][1]);
        ctx.lineTo(pts[2][0], pts[2][1]);
        ctx.stroke();
      }

      // Top Left: Track Title / Artist
      ctx.font = `600 ${fs}px 'JetBrains Mono', monospace`;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillStyle = hudCol;
      const maxLabelW = Math.round(width * 0.56);
      const rawLabel = artist ? `${title} // ${artist}` : title;
      let label = rawLabel;
      while (label.length > 6 && ctx.measureText(label).width > maxLabelW) {
        label = label.slice(0, -1);
      }
      if (label !== rawLabel) {
        label = label.replace(/\s+\S*$/, '').replace(/(?:\s*\/\/|\s+x)\s*$/i, '').trimEnd() + '…';
      }
      ctx.fillText(label, mx + arm * 0.65, topY + arm * 0.62);

      // Top Right: REC blink + BPM
      const recOn = Math.floor(timeMs / 480) % 2 === 0;
      const rightEdge = width - mx - arm * 0.55;
      ctx.textAlign = 'right';
      ctx.fillStyle = hudCol;
      const bpmText = `REC  ${Math.round(bpm || 120)} BPM`;
      ctx.fillText(bpmText, rightEdge, topY + arm * 0.62);
      if (recOn) {
        const tw = ctx.measureText(bpmText).width;
        ctx.fillStyle = '#ff4d6d';
        ctx.beginPath();
        ctx.arc(rightEdge - tw - 14, topY + arm * 0.62, 6, 0, Math.PI * 2);
        ctx.fill();
      }

      // Bottom Left: Timecode
      ctx.textAlign = 'left';
      ctx.fillStyle = hudCol;
      ctx.fillText(fmtClock(timeMs), mx + arm * 0.65, botY - arm * 0.62);

      // Bottom Center: Mini 12-bar live beat spectrum + progress hairline
      const barZoneW = width * 0.28;
      const bx0 = width * 0.5 - barZoneW * 0.5;
      const barsN = 12;
      const bw = Math.max(4, barZoneW / barsN - 5);
      for (let i = 0; i < barsN; i++) {
        const mix = i < 4 ? bass : i < 8 ? mid : high;
        const harm = 0.55 + 0.45 * Math.sin(timeMs * 0.008 + i * 0.9);
        const bh = Math.max(4, Math.round(mix * harm * 28));
        ctx.fillStyle = hexRgba(i % 2 === 0 ? primary : '#ff9ee3', 0.52);
        ctx.fillRect(bx0 + i * (bw + 5), botY - arm * 0.45 - bh, bw, bh);
      }
      const prog = durationMs > 0 ? Math.max(0, Math.min(1, timeMs / durationMs)) : 0;
      const lineY = botY - arm * 0.18;
      ctx.fillStyle = 'rgba(205,220,250,0.22)';
      ctx.fillRect(bx0, lineY, barZoneW, 2.5);
      ctx.fillStyle = primary;
      ctx.fillRect(bx0, lineY, barZoneW * prog, 2.5);

      // Bottom Right: Line counter
      ctx.textAlign = 'right';
      ctx.fillStyle = hudCol;
      ctx.fillText(
        `LINE ${String(lineIndex + 1).padStart(2, '0')}/${String(Math.max(1, totalLines)).padStart(2, '0')}`,
        rightEdge,
        botY - arm * 0.62,
      );

      // Extra reticle & telemetry readout in full-telemetry mode (hologram-scifi / glitch-cyber)
      if (hudMode === 'full-telemetry') {
        const rx = width - mx - 70;
        const ry = topY + 115;
        ctx.strokeStyle = hexRgba(primary, 0.35);
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.arc(rx, ry, 34, 0, Math.PI * 2);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(rx, ry, 20, timeMs * 0.003, timeMs * 0.003 + Math.PI * 1.3);
        ctx.stroke();
        ctx.font = `500 ${Math.round(fs * 0.72)}px 'JetBrains Mono', monospace`;
        ctx.textAlign = 'right';
        ctx.fillStyle = hexRgba(primary, 0.72);
        ctx.fillText(`X:${Math.round(caretScreenX)} Y:${Math.round(caretScreenY)}`, rx - 46, ry);
      }
      ctx.restore();
    }

    // 7) Interlude Beat-Drop Banner
    const activeInt = interludes.find((it) => timeMs >= it.startMs && timeMs <= it.endMs);
    if (activeInt && hudMode !== 'off') {
      const p = (timeMs - activeInt.startMs) / Math.max(1, activeInt.endMs - activeInt.startMs);
      const a = Math.sin(Math.PI * p) * 0.9;
      ctx.save();
      ctx.font = `700 ${Math.round(Math.min(width, height) * 0.026)}px 'JetBrains Mono', monospace`;
      ctx.textAlign = 'center';
      ctx.fillStyle = hexRgba(primary, a);
      ctx.fillText(`[ ${activeInt.label} ]`, width * 0.5, height * 0.34);
      ctx.restore();
    }
  }, [
    width, height, timeMs, durationMs, bass, mid, high, bpm, title, artist,
    lineIndex, totalLines, caretScreenX, caretScreenY, isTyping, isKime,
    accentColor, hudMode, particles, glitchAmount, koma, seed, preset, events, interludes,
  ]);

  const showPill = Boolean(lyricPill && activeLine && activeLine.lyricSource && activeLine.kind !== 'declaration' && activeLine.kind !== 'closer');
  const isPortrait = height > width;
  const pillAge = activeLine ? Math.max(0, timeMs - activeLine.startMs) : 0;
  const pillPop = Math.min(1, pillAge / 180);
  const pillBarScale = activeLine
    ? Math.max(0, Math.min(1, (timeMs - activeLine.startMs) / Math.max(200, activeLine.endMs - activeLine.startMs)))
    : 0;

  return (
    <>
      <canvas
        ref={ref}
        width={width}
        height={height}
        style={{
          position: 'absolute',
          inset: 0,
          width: '100%',
          height: '100%',
          pointerEvents: 'none',
          zIndex: 14,
        }}
      />
      {showPill && activeLine && (
        <div
          style={{
            position: 'absolute',
            left: '50%',
            bottom: isPortrait ? Math.round(height * 0.195) : 72,
            transform: `translate(-50%, ${((1 - pillPop) * 14).toFixed(1)}px) scale(${(0.94 + 0.06 * pillPop).toFixed(3)})`,
            opacity: pillPop,
            maxWidth: '86%',
            padding: isPortrait ? '16px 28px 18px' : '12px 24px 14px',
            borderRadius: 999,
            backgroundColor: 'rgba(10, 14, 24, 0.86)',
            boxShadow: `inset 0 1px 0 rgba(255,255,255,0.22), inset 0 0 0 1px rgba(125,207,255,0.24), 0 14px 40px rgba(0,0,0,0.65)`,
            zIndex: 15,
            pointerEvents: 'none',
            textAlign: 'center',
          }}
        >
          <div
            style={{
              color: '#eef2ff',
              fontSize: isPortrait ? 30 : 24,
              fontWeight: 600,
              letterSpacing: '0.01em',
              whiteSpace: 'nowrap',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
            }}
          >
            <span style={{ color: isKime ? '#ff4d6d' : accentColor, marginRight: 10 }}>♪</span>
            {activeLine.lyricSource}
          </div>
          <div
            style={{
              marginTop: 8,
              height: 3,
              width: '100%',
              borderRadius: 99,
              backgroundColor: 'rgba(255,255,255,0.12)',
              overflow: 'hidden',
            }}
          >
            <div
              style={{
                width: `${Math.round(pillBarScale * 100)}%`,
                height: '100%',
                background: isKime
                  ? 'linear-gradient(90deg, #ff4d6d, #ff9ee3)'
                  : `linear-gradient(90deg, ${accentColor}, #c099ff)`,
              }}
            />
          </div>
        </div>
      )}
    </>
  );
};
