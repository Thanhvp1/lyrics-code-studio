import React from 'react';
import type { CodeLine, CodeToken, EntranceModeId, InterludeSpan, TokenType } from '../types';

const FONT_STACK = `'JetBrains Mono', 'Fira Code', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace`;
const COMMENT_DIM_COLOR = '#6d7394';

function clamp01(v: number): number {
  return v <= 0 ? 0 : v >= 1 ? 1 : v;
}

function outQuint(t: number): number {
  const k = clamp01(t);
  return 1 - Math.pow(1 - k, 5);
}

function outBack(t: number, overshoot = 2.0): number {
  const k = clamp01(t);
  const c1 = overshoot;
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(k - 1, 3) + c1 * Math.pow(k - 1, 2);
}

function outExpo(t: number): number {
  const k = clamp01(t);
  return k >= 1 ? 1 : 1 - Math.pow(2, -10 * k);
}

function sliceTokens(tokens: CodeToken[], maxChars: number): CodeToken[] {
  if (maxChars <= 0) return [];
  const out: CodeToken[] = [];
  let rem = maxChars;
  for (const t of tokens) {
    if (rem <= 0) break;
    if (t.text.length <= rem) {
      out.push(t);
      rem -= t.text.length;
    } else {
      out.push({ text: t.text.slice(0, rem), type: t.type });
      rem = 0;
    }
  }
  return out;
}

export function renderCleanTokens(params: {
  tokens: CodeToken[];
  line: CodeLine;
  palette: Record<TokenType, string>;
  isActive: boolean;
  contDist: number;
  isCyber: boolean;
  isHologram: boolean;
  entranceMode: EntranceModeId;
  timeMs: number;
  chromaGhost: number;
  isNeonChrome: boolean;
  isReflection?: boolean;
  highContrastOverlay?: boolean;
}): React.ReactNode {
  const {
    tokens,
    line,
    palette,
    isActive,
    contDist,
    isCyber,
    isHologram,
    entranceMode,
    timeMs,
    chromaGhost,
    isNeonChrome,
    isReflection = false,
    highContrastOverlay = false,
  } = params;

  const ts = line.charTimestampsMs || [];
  const distInt = Math.round(contDist);

  // Subtle single-copy chromatic edge fringe (NO lagged duplicate characters!)
  const fringe =
    isActive && !isReflection && chromaGhost > 0.15
      ? `, ${(chromaGhost * 2.2).toFixed(1)}px 0 0 rgba(0,246,255,${(chromaGhost * 0.45).toFixed(2)}), -${(chromaGhost * 2.2).toFixed(1)}px 0 0 rgba(255,46,151,${(chromaGhost * 0.45).toFixed(2)})`
      : '';

  // Word-level timing map for jizura-word-slam
  const charWordStart: number[] = [];
  if (isActive && !isReflection && entranceMode === 'jizura-word-slam') {
    const raw = line.rawCode;
    let wStart = 0;
    for (let i = 0; i < raw.length; i++) {
      if (i === 0 || /\s/.test(raw[i - 1])) wStart = ts[Math.min(ts.length - 1, i)] ?? line.startMs;
      charWordStart.push(wStart);
    }
  }

  const contrastShadow =
    highContrastOverlay && !isReflection
      ? '0 2px 9px rgba(2, 5, 14, 0.94), 0 0 2.5px rgba(2, 5, 14, 0.98)'
      : '';

  let globalCharIdx = 0;
  return tokens.map((tok, ti) => {
    let color = palette[tok.type] || palette.plain;
    let baseShadow: string | undefined;

    if (tok.type === 'commentGlow') {
      if (isActive) {
        color = palette.commentGlow;
        baseShadow = isCyber
          ? '0 0 14px rgba(255,46,151,0.78), 0 0 28px rgba(255,46,151,0.34)'
          : '0 0 16px rgba(255,158,227,0.68), 0 0 32px rgba(255,130,210,0.30)';
      } else if (distInt <= 1) {
        color = '#a68ab0';
      } else {
        color = COMMENT_DIM_COLOR;
      }
    } else if (isActive && !isReflection) {
      if (isNeonChrome) {
        baseShadow = `0 0 10px ${color}aa, 0 0 24px ${color}55`;
      } else if (tok.type === 'function' || tok.type === 'string' || tok.type === 'identifier') {
        baseShadow = `0 0 12px ${color}44`;
      } else if (tok.type === 'keyword') {
        baseShadow = `0 0 10px ${color}3d`;
      }
    }

    const shadowParts: string[] = [];
    if (baseShadow) shadowParts.push(baseShadow);
    if (fringe) shadowParts.push(fringe.slice(2));
    if (contrastShadow) shadowParts.push(contrastShadow);
    const textShadow = shadowParts.length ? shadowParts.join(', ') : undefined;
    const commonStyle: React.CSSProperties = {
      color,
      textShadow,
      fontStyle: tok.type === 'commentGlow' && isActive ? 'italic' : 'normal',
      fontWeight: tok.type === 'commentGlow' ? 500 : 600,
    };

    const lastCharTs = ts.length > 0 ? ts[ts.length - 1] : line.endMs;
    const isSettling = !isReflection && timeMs >= (ts[0] ?? line.startMs) && timeMs <= lastCharTs + 220;
    if ((!isActive && !isSettling) || isReflection) {
      globalCharIdx += tok.text.length;
      return (
        <span key={ti} style={commonStyle}>
          {tok.text}
        </span>
      );
    }

    // For active or settling line, animate newly revealed characters cleanly while keeping settled text static & crisp
    const spans: React.ReactNode[] = [];
    let staticBuf = '';
    const flushStatic = (keySuffix: number) => {
      if (staticBuf) {
        spans.push(
          <span key={`${ti}-s-${keySuffix}`} style={commonStyle}>
            {staticBuf}
          </span>,
        );
        staticBuf = '';
      }
    };

    for (let ci = 0; ci < tok.text.length; ci++) {
      const ch = tok.text[ci];
      const idx = globalCharIdx++;
      const cTs = ts[Math.min(ts.length - 1, idx)] ?? line.startMs;
      const ageMs = timeMs - cTs;
      if (ageMs < 0) continue;

      if (entranceMode === 'congabuon-flow') {
        if (ageMs >= 0 && ageMs < 78) {
          flushStatic(ci);
          const p = clamp01(ageMs / 78);
          spans.push(
            <span
              key={`${ti}-c-${ci}`}
              style={{
                ...commonStyle,
                display: 'inline-block',
                opacity: 0.25 + 0.75 * p,
                transform: `translateY(${((1 - p) * 2.5).toFixed(2)}px)`,
              }}
            >
              {ch === ' ' ? '\u00A0' : ch}
            </span>,
          );
          continue;
        }
      } else if (entranceMode === 'jizura-caret-compose') {
        if (ageMs >= 0 && ageMs < 110 && ch.trim()) {
          flushStatic(ci);
          const showBox = ageMs < 55;
          spans.push(
            <span
              key={`${ti}-c-${ci}`}
              style={{
                ...commonStyle,
                display: 'inline-block',
                color: 'transparent',
                WebkitTextStroke: `1.5px ${isHologram ? '#38f8ff' : color}`,
                outline: showBox ? `1px solid ${isHologram ? '#38f8ffaa' : '#7dcfff99'}` : undefined,
                outlineOffset: showBox ? 1 : undefined,
              }}
            >
              {ch}
            </span>,
          );
          continue;
        }
      } else if (entranceMode === 'jizura-rise-mask') {
        if (ageMs >= 0 && ageMs < 155) {
          flushStatic(ci);
          const p = outQuint(ageMs / 155);
          spans.push(
            <span
              key={`${ti}-c-${ci}`}
              style={{
                ...commonStyle,
                display: 'inline-block',
                opacity: Math.min(1, 0.15 + p * 0.95),
                transform: `translateY(${((1 - p) * 0.58).toFixed(3)}em)`,
              }}
            >
              {ch === ' ' ? '\u00A0' : ch}
            </span>,
          );
          continue;
        }
      } else if (entranceMode === 'jizura-elastic-pop') {
        if (ageMs >= 0 && ageMs < 165) {
          flushStatic(ci);
          const s = 0.45 + 0.55 * outBack(ageMs / 165, 2.0);
          spans.push(
            <span
              key={`${ti}-c-${ci}`}
              style={{
                ...commonStyle,
                display: 'inline-block',
                opacity: clamp01(ageMs / 45),
                transform: `scale(${s.toFixed(3)})`,
                transformOrigin: 'center 68%',
              }}
            >
              {ch === ' ' ? '\u00A0' : ch}
            </span>,
          );
          continue;
        }
      } else if (entranceMode === 'jizura-word-slam') {
        const wAge = timeMs - (charWordStart[idx] ?? cTs);
        if (wAge >= 0 && wAge < 170) {
          flushStatic(ci);
          const p = outExpo(wAge / 170);
          const s = 1 + 0.42 * (1 - p);
          spans.push(
            <span
              key={`${ti}-c-${ci}`}
              style={{
                ...commonStyle,
                display: 'inline-block',
                opacity: clamp01(wAge / 42),
                transform: `scale(${s.toFixed(3)}) translateY(${((1 - p) * -4).toFixed(1)}px)`,
                transformOrigin: 'center center',
              }}
            >
              {ch === ' ' ? '\u00A0' : ch}
            </span>,
          );
          continue;
        }
      } else if (entranceMode === 'jizura-rule-slide') {
        if (ageMs >= 0 && ageMs < 130) {
          flushStatic(ci);
          const p = outExpo(ageMs / 130);
          spans.push(
            <span
              key={`${ti}-c-${ci}`}
              style={{
                ...commonStyle,
                display: 'inline-block',
                opacity: clamp01(ageMs / 50),
                transform: `translateX(${((1 - p) * -10).toFixed(2)}px)`,
              }}
            >
              {ch === ' ' ? '\u00A0' : ch}
            </span>,
          );
          continue;
        }
      }

      staticBuf += ch;
    }

    flushStatic(tok.text.length);
    return <React.Fragment key={ti}>{spans}</React.Fragment>;
  });
}

export const WavyErrorSquiggle: React.FC<{
  startPx: number;
  widthPx: number;
  bottomOffsetPx: number;
  color?: string;
}> = ({ startPx, widthPx, bottomOffsetPx, color = '#ff4d6d' }) => {
  if (widthPx <= 6) return null;
  const waveAmp = 3.5;
  const waveLen = 14;
  const h = 10;
  let d = `M 0 ${h / 2}`;
  for (let x = 0; x < widthPx; x += waveLen / 2) {
    const dir = Math.floor(x / (waveLen / 2)) % 2 === 0 ? -1 : 1;
    const nx = Math.min(widthPx, x + waveLen / 2);
    const mx = (x + nx) / 2;
    d += ` Q ${mx.toFixed(1)} ${(h / 2 + dir * waveAmp).toFixed(1)}, ${nx.toFixed(1)} ${(h / 2).toFixed(1)}`;
  }
  return (
    <svg
      width={widthPx}
      height={h}
      viewBox={`0 0 ${widthPx} ${h}`}
      style={{
        position: 'absolute',
        left: startPx,
        bottom: bottomOffsetPx,
        overflow: 'visible',
        pointerEvents: 'none',
        filter: `drop-shadow(0 0 6px ${color}bb)`,
      }}
    >
      <path d={d} fill="none" stroke={color} strokeWidth={3.2} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
};

/**
 * Diegetic Terminal Progress Bar (adapted from @congabuon t=52s `// deleting... [■■■■■■■■]`)
 * Shown automatically inside instrumental interlude gaps when `showInterludeBar` is enabled.
 */
export const InterludeProgressRow: React.FC<{
  interlude: InterludeSpan;
  timeMs: number;
  topPx: number;
  leftPx: number;
  indentPx: number;
  fontSize: number;
  lineHeightPx: number;
  charWidth: number;
  accentColor: string;
  showReflection: boolean;
  highContrastOverlay?: boolean;
}> = ({ interlude, timeMs, topPx, leftPx, indentPx, fontSize, lineHeightPx, charWidth, accentColor, showReflection, highContrastOverlay = false }) => {
  const dur = Math.max(400, interlude.endMs - interlude.startMs);
  const prog = clamp01((timeMs - interlude.startMs) / dur);
  const totalBlocks = 10;
  const filled = Math.min(totalBlocks, Math.floor(prog * (totalBlocks + 0.35)));
  const fade = Math.min(1, Math.min((timeMs - interlude.startMs) / 220, (interlude.endMs - timeMs) / 220));
  const dotCycle = (Math.floor(Math.max(0, timeMs - interlude.startMs) / 240) % 6) + 1;
  const label = `// loading${'.'.repeat(dotCycle).padEnd(6, ' ')}`;
  const contrastTs = highContrastOverlay ? '0 2px 9px rgba(2, 5, 14, 0.94), 0 0 2.5px rgba(2, 5, 14, 0.98)' : undefined;

  const rowContent = (
    <div style={{ display: 'inline-flex', alignItems: 'center', fontFamily: FONT_STACK, fontSize, lineHeight: `${lineHeightPx}px`, whiteSpace: 'pre', textShadow: contrastTs }}>
      <span style={{ display: 'inline-block', width: indentPx }} />
      <span style={{ color: '#ff9ee3', fontStyle: 'italic', marginRight: charWidth * 0.6 }}>{label}</span>
      <span style={{ color: '#ff757f', fontWeight: 700 }}>[</span>
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: Math.max(3, Math.round(charWidth * 0.14)), margin: `0 ${Math.round(charWidth * 0.15)}px` }}>
        {Array.from({ length: totalBlocks }, (_, b) => {
          const on = b < filled;
          return (
            <span
              key={b}
              style={{
                display: 'inline-block',
                width: Math.round(charWidth * 0.72),
                height: Math.round(fontSize * 0.72),
                borderRadius: 3,
                backgroundColor: on ? accentColor : 'rgba(130, 150, 195, 0.22)',
                boxShadow: on ? `0 0 12px ${accentColor}cc` : undefined,
              }}
            />
          );
        })}
      </span>
      <span style={{ color: '#ff757f', fontWeight: 700 }}>]</span>
    </div>
  );

  return (
    <div style={{ position: 'absolute', left: leftPx, top: topPx, height: lineHeightPx, opacity: fade, pointerEvents: 'none' }}>
      {rowContent}
      {showReflection && (
        <div
          style={{
            position: 'absolute',
            left: 0,
            top: lineHeightPx + 4,
            transform: 'scaleY(-1)',
            transformOrigin: 'center center',
            opacity: 0.22,
            filter: 'blur(2px)',
            WebkitMaskImage: 'linear-gradient(to bottom, rgba(0,0,0,0) 18%, rgba(0,0,0,0.9) 100%)',
            maskImage: 'linear-gradient(to bottom, rgba(0,0,0,0) 18%, rgba(0,0,0,0.9) 100%)',
          }}
        >
          {rowContent}
        </div>
      )}
    </div>
  );
};

export function getVisibleSlice(tokens: CodeToken[], floatChars: number): CodeToken[] {
  return sliceTokens(tokens, Math.ceil(Math.max(0, floatChars)));
}
