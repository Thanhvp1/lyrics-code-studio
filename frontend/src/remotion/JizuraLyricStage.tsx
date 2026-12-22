import React from 'react';
import type { CodeLine, LineChoreography, LyricStageModeId } from '../types';

function clamp01(v: number): number {
  return v <= 0 ? 0 : v >= 1 ? 1 : v;
}

function outBack(t: number, overshoot = 1.9): number {
  const k = clamp01(t);
  const c1 = overshoot;
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(k - 1, 3) + c1 * Math.pow(k - 1, 2);
}

/**
 * JIZURA Lyric Stage Layers (adapted from 852wa/JIZURA typo1, kinetic1, treattrans):
 * - pure-macro-code: obsidian #010206 + subtle beat glow (@congabuon signature)
 * - jizura-karaoke-sweep: safe-zone glass pill with continuous word-timed highlight sweep
 * - jizura-key-split: giant editorial background focusWord + hairline rules + No.XX / YY
 * - jizura-slam-stack: stacked kinetic lyric words in upper depth synced to singing cadence
 * - jizura-neon-chrome: soft ambient neon aura + moving metallic sheen across the active focal bar
 */
export const JizuraLyricStage: React.FC<{
  mode: LyricStageModeId;
  width: number;
  height: number;
  timeMs: number;
  bass: number;
  activeLine: CodeLine | undefined;
  activeChoreo: LineChoreography | undefined;
  activeIdx: number;
  totalLines: number;
  accentColor: string;
  isKime: boolean;
  layer?: 'bg' | 'pill' | 'both';
}> = ({
  mode,
  width,
  height,
  timeMs,
  bass,
  activeLine,
  activeChoreo,
  activeIdx,
  totalLines,
  accentColor,
  isKime,
  layer = 'both',
}) => {
  const showBg = layer === 'bg' || layer === 'both';
  const showPill = layer === 'pill' || layer === 'both';
  const isPortrait = height > width;
  const lineStart = activeLine?.startMs ?? 0;
  const lineEnd = activeLine?.endMs ?? lineStart + 1800;
  const lt = Math.max(0, timeMs - lineStart);
  const dur = Math.max(300, lineEnd - lineStart);
  const prog = clamp01(lt / dur);
  const fade = Math.min(1, lt / 200);
  const lyric = (activeLine?.lyricSource || '').trim();
  const focus = (activeChoreo?.focusWord || lyric.split(/\s+/).slice(-2).join(' ') || '').toUpperCase();

  // Pure obsidian beat-reactive glow shared behind all modes
  const glowColor = isKime
    ? `rgba(116, 20, 56, ${0.30 + bass * 0.16})`
    : mode === 'jizura-neon-chrome'
      ? `rgba(16, 86, 118, ${0.32 + bass * 0.16})`
      : `rgba(42, 30, 86, ${0.28 + bass * 0.14})`;

  if (!showBg && (!showPill || mode !== 'jizura-karaoke-sweep')) return null;

  return (
    <div style={{ position: 'absolute', inset: 0, pointerEvents: 'none', zIndex: layer === 'pill' ? 12 : 2, overflow: 'hidden' }}>
      {/* Soft obsidian focal aura */}
      {showBg && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            background: `radial-gradient(ellipse 84% 58% at 52% 50%, ${glowColor} 0%, rgba(1, 2, 6, 0) 72%)`,
          }}
        />
      )}

      {/* Mode 3: JIZURA Key-Word Split (tyKeySplit) */}
      {showBg && mode === 'jizura-key-split' && focus && activeLine?.kind !== 'declaration' && activeLine?.kind !== 'closer' && (
        <>
          <div
            style={{
              position: 'absolute',
              left: 0,
              right: 0,
              top: isPortrait ? '22%' : '14%',
              textAlign: 'center',
              fontFamily: `'Inter', system-ui, sans-serif`,
              fontSize: isPortrait ? Math.round(width * 0.21) : Math.round(height * 0.28),
              fontWeight: 900,
              letterSpacing: '0.04em',
              color: 'transparent',
              WebkitTextStroke: `2.5px ${isKime ? 'rgba(255,90,125,0.22)' : 'rgba(134,225,252,0.18)'}`,
              transform: `scale(${(0.96 + prog * 0.04 + bass * 0.02).toFixed(4)})`,
              opacity: fade * 0.92,
              whiteSpace: 'nowrap',
            }}
          >
            {focus.split(' ')[0]}
          </div>

          <div
            style={{
              position: 'absolute',
              left: isPortrait ? '16%' : '22%',
              right: isPortrait ? '16%' : '22%',
              bottom: isPortrait ? '22.5%' : '12%',
              opacity: fade * 0.72,
            }}
          >
            <div style={{ height: 1, backgroundColor: 'rgba(205,220,250,0.20)', marginBottom: 14, transform: `scaleX(${Math.min(1, lt / 380).toFixed(3)})`, transformOrigin: 'left center' }} />
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                fontFamily: `'JetBrains Mono', monospace`,
                fontSize: isPortrait ? 22 : 18,
                letterSpacing: '0.12em',
                color: 'rgba(205,220,250,0.52)',
              }}
            >
              <span>No.{String(activeIdx + 1).padStart(2, '0')} / {String(Math.max(1, totalLines)).padStart(2, '0')}</span>
              <span style={{ color: accentColor, fontWeight: 700 }}>{focus}</span>
            </div>
          </div>
        </>
      )}

      {/* Mode 4: JIZURA Kinetic Slam Stack (knSlamStack) */}
      {showBg && mode === 'jizura-slam-stack' && lyric && activeLine?.kind !== 'declaration' && activeLine?.kind !== 'closer' && (
        <div
          style={{
            position: 'absolute',
            left: '6%',
            right: '6%',
            top: isPortrait ? '13.5%' : '8%',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: isPortrait ? 8 : 4,
          }}
        >
          {lyric
            .split(/\s+/)
            .filter(Boolean)
            .slice(0, 4)
            .map((word, wi, arr) => {
              const stepMs = Math.min(340, (dur * 0.6) / Math.max(1, arr.length));
              const wp = clamp01((lt - wi * stepMs) / 220);
              if (wp <= 0) return null;
              const s = 1 + (1 - outBack(wp, 1.8)) * 0.45;
              const isLast = wi === arr.length - 1;
              return (
                <div
                  key={`${activeIdx}-${wi}`}
                  style={{
                    fontFamily: `'Inter', system-ui, sans-serif`,
                    fontSize: isPortrait ? Math.round(width * 0.082) : Math.round(height * 0.095),
                    fontWeight: 900,
                    lineHeight: 1.0,
                    letterSpacing: '0.03em',
                    color: isLast ? (isKime ? 'rgba(255,95,130,0.22)' : 'rgba(255,158,227,0.18)') : 'rgba(134,225,252,0.12)',
                    transform: `scale(${s.toFixed(3)})`,
                    opacity: wp,
                  }}
                >
                  {word.toUpperCase()}
                </div>
              );
            })}
        </div>
      )}

      {/* Mode 5: JIZURA Neon & Chrome Sweep */}
      {showBg && mode === 'jizura-neon-chrome' && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            background: `linear-gradient(115deg, transparent ${(prog * 140 - 35).toFixed(1)}%, rgba(125,207,255,0.08) ${(prog * 140 - 10).toFixed(1)}%, rgba(255,158,227,0.08) ${(prog * 140 + 4).toFixed(1)}%, transparent ${(prog * 140 + 28).toFixed(1)}%)`,
            opacity: 0.9,
          }}
        />
      )}

      {/* Mode 2: JIZURA Karaoke Sweep Safe-Zone Pill */}
      {showPill && mode === 'jizura-karaoke-sweep' && lyric && activeLine?.kind !== 'declaration' && activeLine?.kind !== 'closer' && (
        <div
          style={{
            position: 'absolute',
            left: '50%',
            bottom: isPortrait ? '17.8%' : '7%',
            transform: 'translateX(-50%)',
            maxWidth: '88%',
            padding: isPortrait ? '16px 32px' : '12px 26px',
            borderRadius: 999,
            backgroundColor: 'rgba(10, 14, 28, 0.86)',
            border: `1.5px solid ${isKime ? 'rgba(255,77,109,0.52)' : 'rgba(125,207,255,0.38)'}`,
            boxShadow: '0 12px 32px rgba(0,0,0,0.55)',
            opacity: fade,
            overflow: 'hidden',
            whiteSpace: 'nowrap',
          }}
        >
          <div style={{ position: 'relative', fontFamily: `'Inter', system-ui, sans-serif`, fontSize: isPortrait ? 32 : 24, fontWeight: 700, letterSpacing: '0.01em' }}>
            <span style={{ color: 'rgba(205, 220, 250, 0.36)' }}>♪ {lyric}</span>
            <span
              style={{
                position: 'absolute',
                left: 0,
                top: 0,
                width: `${(prog * 100).toFixed(2)}%`,
                overflow: 'hidden',
                whiteSpace: 'nowrap',
                color: '#ffffff',
                textShadow: isKime ? '0 0 12px rgba(255,95,130,0.85)' : '0 0 12px rgba(125,207,255,0.85)',
              }}
            >
              ♪ {lyric}
            </span>
          </div>
          <div
            style={{
              position: 'absolute',
              left: 20,
              right: 20,
              bottom: 6,
              height: 3,
              borderRadius: 99,
              backgroundColor: 'rgba(255,255,255,0.10)',
            }}
          >
            <div
              style={{
                width: `${(prog * 100).toFixed(2)}%`,
                height: '100%',
                borderRadius: 99,
                background: isKime ? 'linear-gradient(90deg, #ff7ec9, #ff4d6d)' : 'linear-gradient(90deg, #7dcfff, #c099ff)',
              }}
            />
          </div>
        </div>
      )}
    </div>
  );
};
