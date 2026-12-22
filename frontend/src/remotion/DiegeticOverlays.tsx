import React, { useEffect, useRef } from 'react';
import type { CodeLine, CodeToken } from '../types';
import { hash01 } from './fxDirector';

const SCRAMBLE_GLYPHS = ['0', '1', '#', '∆', '◈', 'λ', '§', '×', '%', '░'];

/**
 * Rolling Glyph Decode (from lemo-opuscar hologram-hud):
 * Recently typed characters (within the last 55ms) briefly cycle through crisp code glyphs
 * before locking into the exact NFC Vietnamese character.
 */
export function applyGlyphScramble(
  tokens: CodeToken[],
  line: CodeLine,
  typedCount: number,
  timeMs: number,
  enabled: boolean,
  seed: number,
): CodeToken[] {
  if (!enabled || typedCount <= 0 || !line.charTimestampsMs || line.charTimestampsMs.length === 0) {
    return tokens;
  }
  const ts = line.charTimestampsMs;
  const out: CodeToken[] = [];
  let charIdx = 0;
  for (const tok of tokens) {
    let text = '';
    for (let i = 0; i < tok.text.length; i++) {
      const ch = tok.text[i];
      const cTs = ts[Math.min(ts.length - 1, charIdx)] ?? 0;
      const age = timeMs - cTs;
      const shouldScramble =
        age >= 0 &&
        age < 55 &&
        !/\s/.test(ch) &&
        ch !== '"' &&
        ch !== ';' &&
        ch !== '(' &&
        ch !== ')' &&
        ch !== '{' &&
        ch !== '}' &&
        charIdx >= typedCount - 2;
      if (shouldScramble) {
        const tick = Math.floor(timeMs / 28);
        const gi = Math.floor(hash01(seed + tick, line.lineIndex, charIdx) * SCRAMBLE_GLYPHS.length) % SCRAMBLE_GLYPHS.length;
        text += SCRAMBLE_GLYPHS[gi];
      } else {
        text += ch;
      }
      charIdx++;
    }
    out.push({ text, type: tok.type });
  }
  return out;
}

/**
 * Target-Lock Brackets & Diegetic IDE Diagnostic Badge (adapted from lemo-opuscar hologram-hud)
 * Rendered directly inside the 3D plane above active `throw Error(...)` / `kime` lines.
 */
export const TargetLockErrorCard: React.FC<{
  line: CodeLine;
  fileName: string;
  timeMs: number;
  leftPx: number;
  topPx: number;
  squiggleStartPx: number;
  squiggleWidthPx: number;
  lineHeightPx: number;
  fontSize: number;
  isHologram: boolean;
}> = ({
  line,
  fileName,
  timeMs,
  leftPx,
  topPx,
  squiggleStartPx,
  squiggleWidthPx,
  lineHeightPx,
  fontSize,
  isHologram,
}) => {
  if (timeMs < line.startMs) return null;
  const lt = Math.max(0, timeMs - line.startMs);
  const p = Math.min(1, lt / 220);
  const ease = 1 - Math.pow(1 - p, 3);
  const accent = isHologram ? '#ff6b4a' : '#ff4d6d';
  const bracketPad = 14 + (1 - ease) * 34;
  const rotDeg = (1 - ease) * 8;
  const flash = lt < 110 ? 0.55 * (1 - lt / 110) : 0;

  const boxLeft = leftPx + Math.max(0, squiggleStartPx) - bracketPad;
  const boxWidth = Math.max(120, squiggleWidthPx + bracketPad * 2);
  const boxTop = topPx - bracketPad * 0.35;
  const boxHeight = lineHeightPx + bracketPad * 0.7;
  const arm = Math.round(fontSize * 0.40);
  // Dock diagnostic badge cleanly BELOW the floor reflection zone with a hologram leader line,
  // staying anchored inside the visible portion of the 3D stage even on long scrolled error lines
  const boxRight = boxLeft + boxWidth;
  const badgeTop = topPx + Math.round(lineHeightPx * 1.98);
  const badgeLeft = Math.round(Math.max(150, Math.min(boxRight - 360, boxLeft + 36)));
  const leaderX0 = Math.round(Math.max(boxLeft + 24, Math.min(boxRight - 24, badgeLeft + 110)));
  const leaderY0 = boxTop + boxHeight;
  const leaderX1 = Math.round(badgeLeft + 24);
  const leaderY1 = badgeTop;

  return (
    <div style={{ position: 'absolute', left: 0, top: 0, pointerEvents: 'none', zIndex: 6 }}>
      {/* Animated 4-corner Target-Lock Brackets */}
      <div
        style={{
          position: 'absolute',
          left: boxLeft,
          top: boxTop,
          width: boxWidth,
          height: boxHeight,
          transform: `rotate(${rotDeg.toFixed(2)}deg)`,
          opacity: 0.35 + ease * 0.65,
        }}
      >
        {[
          { left: 0, top: 0, bt: true, bl: true },
          { right: 0, top: 0, bt: true, br: true },
          { left: 0, bottom: 0, bb: true, bl: true },
          { right: 0, bottom: 0, bb: true, br: true },
        ].map((c, idx) => (
          <div
            key={idx}
            style={{
              position: 'absolute',
              width: arm,
              height: arm,
              left: c.left,
              right: c.right,
              top: c.top,
              bottom: c.bottom,
              borderTop: c.bt ? `3px solid ${flash > 0.2 ? '#ffffff' : accent}` : undefined,
              borderBottom: c.bb ? `3px solid ${flash > 0.2 ? '#ffffff' : accent}` : undefined,
              borderLeft: c.bl ? `3px solid ${flash > 0.2 ? '#ffffff' : accent}` : undefined,
              borderRight: c.br ? `3px solid ${flash > 0.2 ? '#ffffff' : accent}` : undefined,
              boxShadow: `0 0 12px ${accent}88`,
            }}
          />
        ))}
      </div>

      {/* Hologram leader line connecting bracket down to diagnostic card (no overlap with prior code line!) */}
      <svg
        width={Math.max(10, Math.abs(leaderX1 - leaderX0) + 60)}
        height={Math.max(10, leaderY1 - leaderY0 + 16)}
        style={{
          position: 'absolute',
          left: Math.min(leaderX0, leaderX1) - 10,
          top: leaderY0,
          overflow: 'visible',
          pointerEvents: 'none',
          opacity: ease * 0.78,
        }}
      >
        <polyline
          points={`${leaderX0 - Math.min(leaderX0, leaderX1) + 10},0 ${leaderX1 - Math.min(leaderX0, leaderX1) + 10},${Math.round((leaderY1 - leaderY0) * 0.55)} ${leaderX1 - Math.min(leaderX0, leaderX1) + 10},${leaderY1 - leaderY0}`}
          fill="none"
          stroke={accent}
          strokeWidth={2}
          strokeDasharray="6 4"
        />
        <circle cx={leaderX0 - Math.min(leaderX0, leaderX1) + 10} cy={0} r={4.5} fill={accent} />
      </svg>

      {/* Opaque-fast Dark-Glass IDE Diagnostic Badge cleanly below reflection */}
      <div
        style={{
          position: 'absolute',
          left: badgeLeft,
          top: badgeTop,
          display: 'inline-flex',
          alignItems: 'center',
          gap: 12,
          padding: `${Math.round(fontSize * 0.14)}px ${Math.round(fontSize * 0.28)}px`,
          borderRadius: 10,
          backgroundColor: 'rgba(20, 8, 18, 0.92)',
          border: `1.5px solid ${accent}bb`,
          boxShadow: `0 10px 30px rgba(0,0,0,0.72), 0 0 24px ${accent}44`,
          transform: `translateY(${((1 - ease) * 14).toFixed(1)}px) scale(${(0.92 + 0.08 * ease).toFixed(3)})`,
          transformOrigin: 'left top',
          opacity: ease,
          whiteSpace: 'nowrap',
        }}
      >
        <span style={{ width: 10, height: 10, borderRadius: 99, backgroundColor: accent, boxShadow: `0 0 10px ${accent}` }} />
        <span style={{ color: '#ff90a4', fontSize: Math.round(fontSize * 0.30), fontWeight: 700, letterSpacing: '0.03em' }}>
          Uncaught EmotionError
        </span>
        <span style={{ color: 'rgba(213,223,245,0.72)', fontSize: Math.round(fontSize * 0.26), fontWeight: 500 }}>
          {fileName}:{line.lineIndex + 1}
        </span>
      </div>
    </div>
  );
};

/**
 * Caret-locked micro-sparks & optical flare rendered inside the exact same 3D transform space
 * as the blinking caret, guaranteeing 0px detachment on every camera angle.
 */
export const CaretSparksLocal: React.FC<{
  x: number;
  y: number;
  timeMs: number;
  accentColor: string;
  intensity: number;
  isKime: boolean;
  seed: number;
}> = ({ x, y, timeMs, accentColor, intensity, isKime, seed }) => {
  if (intensity <= 0.05) return null;
  const count = Math.round((isKime ? 10 : 6) * intensity);
  const step = Math.floor(timeMs / 45);
  const tLocal = (timeMs % 300) / 300;
  const col = isKime ? '#ff4d6d' : accentColor;

  return (
    <div style={{ position: 'absolute', left: x, top: y, width: 0, height: 0, pointerEvents: 'none', zIndex: 8 }}>
      {Array.from({ length: count }, (_, i) => {
        const life = (tLocal + i * 0.19) % 1;
        const ang = -Math.PI * 0.92 + hash01(seed + step, i, 7) * Math.PI * 1.15;
        const spd = (42 + hash01(seed, i, 13) * 115) * (isKime ? 1.25 : 1);
        const sx = Math.cos(ang) * spd * life;
        const sy = Math.sin(ang) * spd * life + 92 * life * life;
        const sz = Math.max(2, (1 - life) * (isKime ? 7 : 5));
        const bg = i % 2 === 0 ? '#ffffff' : col;
        return (
          <div
            key={i}
            style={{
              position: 'absolute',
              left: sx - sz / 2,
              top: sy - sz / 2,
              width: sz,
              height: sz,
              borderRadius: 99,
              backgroundColor: bg,
              opacity: (1 - life) * 0.92,
              boxShadow: `0 0 8px ${bg}`,
            }}
          />
        );
      })}
    </div>
  );
};

// 12x12 pixel coder-cat sprite (inspired by lemo-opuscar living-screencast)
const CAT_SPRITE_A = [
  '..#......#..',
  '.###....###.',
  '.##########.',
  '.##.####.##.',
  '.##W####W##.',
  '.####PP####.',
  '.##########.',
  '..########..',
  '..#.#..#.#..',
  '..#.#..#.#..',
];
const CAT_SPRITE_B = [
  '..#......#..',
  '.###....###.',
  '.##########.',
  '.##.####.##.',
  '.##W####W##.',
  '.####PP####.',
  '.##########.',
  '..########..',
  '...#.#.#.#..',
  '...#.#.#.#..',
];

export const PixelMascot: React.FC<{
  x: number;
  y: number;
  bass: number;
  timeMs: number;
  isTyping: boolean;
  isError: boolean;
  accentColor: string;
  sizePx?: number;
}> = ({ x, y, bass, timeMs, isTyping, isError, accentColor, sizePx = 68 }) => {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    const ctx = cv.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.imageSmoothingEnabled = false;

    const frameStep = Math.floor(timeMs / 130);
    const sprite = isTyping && frameStep % 2 === 1 ? CAT_SPRITE_B : CAT_SPRITE_A;
    const cell = 5;
    const ox = 2;
    const oy = 10;

    for (let r = 0; r < sprite.length; r++) {
      const row = sprite[r];
      for (let c = 0; c < row.length; c++) {
        const ch = row[c];
        if (ch === '.') continue;
        ctx.fillStyle =
          ch === 'W'
            ? '#ffffff'
            : ch === 'P'
              ? (isError ? '#ff4d6d' : '#ff9ee3')
              : (isError ? '#ff6b7f' : accentColor);
        ctx.fillRect(ox + c * cell, oy + r * cell, cell, cell);
      }
    }

    // Pixel "!" alert bubble on error lines
    if (isError) {
      ctx.fillStyle = '#ff4d6d';
      ctx.fillRect(28, 0, 5, 7);
      ctx.fillRect(28, 9, 5, 4);
    }
  }, [timeMs, isTyping, isError, accentColor]);

  const bounceY = -Math.round(bass * 16 + (isTyping ? Math.abs(Math.sin(timeMs * 0.015)) * 10 : 0));
  const sqX = 1 + bass * 0.14;
  const sqY = 1 - bass * 0.10;

  return (
    <canvas
      ref={ref}
      width={64}
      height={64}
      style={{
        position: 'absolute',
        left: x - sizePx * 0.45,
        top: y - sizePx * 0.86 + bounceY,
        width: sizePx,
        height: sizePx,
        imageRendering: 'pixelated',
        transform: `scale(${sqX.toFixed(3)}, ${sqY.toFixed(3)})`,
        transformOrigin: 'center bottom',
        pointerEvents: 'none',
        zIndex: 7,
        filter: `drop-shadow(0 0 10px ${isError ? 'rgba(255,77,109,0.75)' : `${accentColor}77`})`,
      }}
    />
  );
};
