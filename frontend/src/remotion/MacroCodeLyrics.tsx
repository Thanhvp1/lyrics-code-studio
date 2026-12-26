import React, { useMemo } from 'react';
import { AbsoluteFill, Audio, useCurrentFrame, useVideoConfig } from 'remotion';
import type { CompositionProps, LineChoreography, TokenType } from '../types';
import { BackdropCanvas } from './BackdropCanvas';
import { applyGlyphScramble, CaretSparksLocal, PixelMascot, TargetLockErrorCard } from './DiegeticOverlays';
import { ForegroundFxCanvas } from './ForegroundFxCanvas';
import { resolveFxPlan } from './fxDirector';
import {
  getActiveLineIndexSmooth,
  getContinuousCharProgress,
  precomputeGimbalTrack,
  sampleGimbalAt,
} from './GimbalCameraSolver';
import { JizuraEngineCanvas } from './JizuraEngineCanvas';
import { JizuraLyricStage } from './JizuraLyricStage';
import { NeonWaterRemixStage } from './NeonWaterRemixStage';
import { getVisibleSlice, InterludeProgressRow, renderCleanTokens, WavyErrorSquiggle } from './SmoothCodeTokens';

// Tokyo Night / One Dark hybrid palette matching reference TikTok @congabuon aesthetic
const TOKEN_COLORS_VSCODE: Record<TokenType, string> = {
  keyword: '#c099ff',
  function: '#7dcfff',
  identifier: '#ff757f',
  string: '#ffc777',
  commentGlow: '#ff9ee3',
  bracketGold: '#ffd580',
  bracketCyan: '#86e1fc',
  operator: '#89ddff',
  plain: '#d5dff5',
};

const TOKEN_COLORS_CYBER: Record<TokenType, string> = {
  keyword: '#ff2e97',
  function: '#00f6ff',
  identifier: '#39ff14',
  string: '#ffe66d',
  commentGlow: '#ff77c8',
  bracketGold: '#ffe66d',
  bracketCyan: '#00f6ff',
  operator: '#ff2e97',
  plain: '#c2f9ff',
};

const TOKEN_COLORS_HOLOGRAM: Record<TokenType, string> = {
  keyword: '#86e1fc',
  function: '#38f8ff',
  identifier: '#ff6b4a',
  string: '#e0fcff',
  commentGlow: '#7df9ff',
  bracketGold: '#ff9e7d',
  bracketCyan: '#38f8ff',
  operator: '#38f8ff',
  plain: '#a8e6f0',
};

const FONT_STACK = `'JetBrains Mono', 'Fira Code', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace`;

function sampleEnvelope(env: number[] | undefined, envFps: number, timeMs: number): number {
  if (!env || env.length === 0) return 0;
  const f = (timeMs / 1000) * (envFps || 30);
  const idx = Math.max(0, Math.min(env.length - 1, Math.floor(f)));
  const nxt = Math.min(env.length - 1, idx + 1);
  const frac = Math.max(0, Math.min(1, f - idx));
  return (env[idx] * (1 - frac) + env[nxt] * frac) / 100;
}

export const MacroCodeLyrics: React.FC<CompositionProps> = (props) => {
  const { width, height } = useVideoConfig();
  if (props.overlayAlphaPack) {
    const halfW = Math.max(64, Math.round(width / 2));
    const paneStyle: React.CSSProperties = {
      position: 'absolute',
      top: 0,
      width: halfW,
      height,
      overflow: 'hidden',
    };
    return (
      <AbsoluteFill style={{ overflow: 'hidden', backgroundColor: '#000000' }}>
        <div style={{ ...paneStyle, left: 0, backgroundColor: '#000000' }}>
          <MacroCodeLyricsInner
            {...props}
            includeAudio={false}
            overlayAlphaPack={false}
            transparentBg={true}
            stageWidthOverride={halfW}
          />
        </div>
        <div style={{ ...paneStyle, left: halfW, backgroundColor: '#FFFFFF' }}>
          <MacroCodeLyricsInner
            {...props}
            includeAudio={false}
            overlayAlphaPack={false}
            transparentBg={true}
            stageWidthOverride={halfW}
          />
        </div>
      </AbsoluteFill>
    );
  }
  const presetChoice = props.presetOverride || props.project?.meta?.preset || 'macro-3d-vscode';
  if (presetChoice === 'neon-water-remix') {
    return (
      <NeonWaterRemixStage
        project={props.project}
        audioUrl={props.audioUrl}
        includeAudio={props.includeAudio}
        startOffsetMs={props.startOffsetMs}
        backdropUrl={props.backdropUrl || props.project?.meta?.backdropUrl || null}
      />
    );
  }
  return <MacroCodeLyricsInner {...props} />;
};

const MacroCodeLyricsInner: React.FC<CompositionProps> = ({
  project,
  audioUrl,
  includeAudio = true,
  startOffsetMs = 0,
  presetOverride,
  fxConfigOverride,
  transparentBg = false,
  visualMode = 'code3d',
  jizuraProject = null,
  stageWidthOverride,
}) => {
  const frame = useCurrentFrame();
  const { width: canvasW, height, fps } = useVideoConfig();
  const width = stageWidthOverride && stageWidthOverride > 0 ? stageWidthOverride : canvasW;

  const preset = presetOverride || project.meta.preset || 'macro-3d-vscode';
  const isCyber = preset === 'cyberpunk-terminal';
  const isSplit = preset === 'macos-split-console';
  const isHologram = preset === 'hologram-hud';
  const isKinetic = preset === 'jizura-kinetic-hybrid';
  const palette = isCyber ? TOKEN_COLORS_CYBER : isHologram ? TOKEN_COLORS_HOLOGRAM : TOKEN_COLORS_VSCODE;

  const timeMs = startOffsetMs + (frame / fps) * 1000;
  const lines = project.lines || [];

  const resolvedVisualMode = visualMode || fxConfigOverride?.visualMode || project.meta?.fxConfig?.visualMode || 'code3d';
  const hasJizuraBack = resolvedVisualMode === 'hybrid' && Boolean(jizuraProject);
  const clearOwnBg = transparentBg || hasJizuraBack;

  if (resolvedVisualMode === 'jizura' && jizuraProject) {
    return (
      <AbsoluteFill style={{ backgroundColor: '#000000', overflow: 'hidden' }}>
        {includeAudio && audioUrl ? <Audio src={audioUrl} /> : null}
        <JizuraEngineCanvas
          jizuraProject={jizuraProject}
          beats={project.beats}
          width={width}
          height={height}
          timeMs={timeMs}
          layer="full"
        />
      </AbsoluteFill>
    );
  }

  // Resolve FX V2 plan deterministically (supports live overrides & legacy projects)
  const fxPlan = useMemo(() => resolveFxPlan(project, fxConfigOverride), [project, fxConfigOverride]);
  const fxCfg = fxPlan.config;
  const choreoByLine = useMemo(() => {
    const map = new Map<number, LineChoreography>();
    for (const ch of fxPlan.lineChoreo) map.set(ch.lineIndex, ch);
    return map;
  }, [fxPlan]);

  const resolvedLayoutZone = fxConfigOverride?.layoutZone || project.meta?.fxConfig?.layoutZone || fxCfg.layoutZone || 'center-free-tb';
  const resolvedScrim = Number(fxConfigOverride?.scrimAmount ?? project.meta?.fxConfig?.scrimAmount ?? fxCfg.scrimAmount ?? 0.42);
  const isTopSafe = !isSplit && resolvedLayoutZone === 'top-safe';

  // Adaptive typography scale for 9:16 vs 16:9 vs 1:1 (compact top-safe zone fits full 48-char lines edge-to-edge)
  const isPortrait = height > width;
  const fontSize = isSplit
    ? isPortrait ? 40 : 34
    : isTopSafe
      ? isPortrait ? 33 : 40
      : isPortrait ? 72 : 54;
  const lineHeightPx = Math.round(fontSize * (isTopSafe ? 1.45 : 1.42));
  const indentSpaces = isTopSafe ? 1 : 2;
  const charWidth = fontSize * 0.602;

  // Deterministic multiband beat pulse
  const bass = sampleEnvelope(project.beats?.bassEnvelope, project.beats?.fps || fps, timeMs);
  const mid = sampleEnvelope(project.beats?.midEnvelope, project.beats?.fps || fps, timeMs);
  const high = sampleEnvelope(project.beats?.highEnvelope, project.beats?.fps || fps, timeMs);

  // V3 clean gimbal & JIZURA stage controls (safe defaults for legacy project.json)
  const cameraMode = fxCfg.cameraMode || 'congabuon-gimbal';
  const entranceMode = fxCfg.entranceMode || 'congabuon-flow';
  const lyricStageMode = fxCfg.lyricStageMode || 'pure-macro-code';
  const showLineNumbers = fxCfg.showLineNumbers ?? true;
  const showInterludeBar = fxCfg.showInterludeBar ?? true;
  const showReflection = fxCfg.showReflection ?? true;
  const isNeonChrome = lyricStageMode === 'jizura-neon-chrome';

  // Precompute analytical critically-damped gimbal track (250 Hz, O(1) lookup per frame)
  const gimbalTrack = useMemo(
    () =>
      precomputeGimbalTrack({
        lines,
        choreoByLine,
        interludes: fxPlan.interludes,
        durationMs: project.meta.durationMs || 30000,
        bpm: project.meta.bpm || 120,
        fontSize,
        indentSpaces,
        lineHeightPx,
        stageWidth: width,
        preset,
        cameraMode,
        cameraMotion: fxCfg.cameraMotion,
        showInterludeBar,
      }),
    [
      lines,
      choreoByLine,
      fxPlan.interludes,
      project.meta.durationMs,
      project.meta.bpm,
      fontSize,
      indentSpaces,
      lineHeightPx,
      width,
      preset,
      cameraMode,
      fxCfg.cameraMotion,
      showInterludeBar,
    ],
  );

  const gimbalPose = sampleGimbalAt(gimbalTrack, timeMs);
  const cam = { x: isTopSafe ? 0 : gimbalPose.camX, y: gimbalPose.camY };
  const camPose = {
    rotX: gimbalPose.rotX,
    rotY: gimbalPose.rotY,
    rotZ: isTopSafe ? gimbalPose.rotZ * 0.55 : gimbalPose.rotZ,
    scale: isTopSafe ? Math.min(1.00, Math.max(0.90, gimbalPose.scale * 0.97)) : gimbalPose.scale,
    offX: isTopSafe ? Math.max(-8, Math.min(8, gimbalPose.offX * 0.25)) : gimbalPose.offX,
    offY: isTopSafe ? Math.max(-16, Math.min(12, gimbalPose.offY * 0.28)) : gimbalPose.offY,
    skewX: gimbalPose.skewX,
  };

  const activeIdx = getActiveLineIndexSmooth(lines, timeMs);
  const activeLine = lines[activeIdx];
  const activeFunctionName = useMemo(() => {
    for (let i = activeIdx; i >= 0; i--) {
      const ln = lines[i];
      if (ln && ln.kind === 'declaration') {
        const m = /\b(?:function|def)\s+([A-Za-z0-9_]+)/.exec(ln.rawCode || '');
        if (m && m[1]) return m[1];
      }
    }
    return project.meta.functionName;
  }, [lines, activeIdx, project.meta.functionName]);
  const floatChars = getContinuousCharProgress(activeLine, timeMs);
  const activeChoreo = activeLine ? choreoByLine.get(activeLine.lineIndex) : undefined;
  const isKime = activeChoreo?.role === 'kime' || activeLine?.kind === 'error';
  const activeAccent = activeChoreo?.accentColor || (isHologram ? '#38f8ff' : isCyber ? '#00f6ff' : '#7dcfff');
  const backdropMode = isHologram ? 'grid-rings' : isCyber ? 'grid-rings' : activeChoreo?.backdropMode || 'aurora';

  const activeInterlude = useMemo(() => {
    if (!showInterludeBar) return undefined;
    return fxPlan.interludes.find((sp) => timeMs >= sp.startMs && timeMs <= sp.endMs);
  }, [showInterludeBar, fxPlan.interludes, timeMs]);

  const activeDoneTyping = activeLine ? timeMs > activeLine.endMs + 180 : false;
  const isCurrentlyTyping = Boolean(activeLine && !activeDoneTyping && !activeInterlude && floatChars > 0.05 && timeMs >= activeLine.startMs);
  const caretOpacity = activeDoneTyping
    ? 0.42 + 0.58 * (0.5 + 0.5 * Math.sin(timeMs * 0.0085))
    : 1;

  // Center focal anchor so the caret stays smoothly framed from the very first glyph
  const stagePadLeft = isSplit ? 70 : isTopSafe ? Math.round(width * 0.060) : Math.round(width * 0.30);
  const activeRowTopPx = isSplit
    ? Math.round(height * 0.42)
    : isTopSafe
      ? Math.round(height * 0.215)
      : Math.round(height * 0.52);

  const visibleStart = Math.max(0, activeIdx - (isTopSafe ? 3 : 5));
  const visibleEnd = Math.min(lines.length - 1, activeIdx + 1);

  const activeIndentPx = activeLine ? activeLine.indent * indentSpaces * charWidth : 0;
  const activeCaretLocalX = activeIndentPx + floatChars * charWidth;
  const caretScreenX = Math.max(
    80,
    Math.min(width - 80, stagePadLeft - cam.x + activeCaretLocalX + camPose.offX - (isTopSafe ? 0 : width * 0.08)),
  );
  const caretScreenY = Math.max(120, Math.min(height - 120, activeRowTopPx + lineHeightPx * 0.5 + camPose.offY));

  const activeLyricWords = useMemo(
    () => (activeLine?.lyricSource || '').split(/\s+/).filter(Boolean),
    [activeLine?.lyricSource],
  );
  const activeLineProgress = activeLine
    ? Math.max(0, Math.min(1, (timeMs - activeLine.startMs) / Math.max(250, activeLine.endMs - activeLine.startMs)))
    : 0;

  // Equalizer bars for macOS split-console preset
  const eqBars = useMemo(() => {
    return Array.from({ length: 24 }, (_, i) => {
      const bandMix = i < 8 ? bass : i < 16 ? mid : high;
      const harmonic = 0.55 + 0.45 * Math.sin(timeMs * 0.007 + i * 0.72);
      return Math.max(0.08, Math.min(1, bandMix * harmonic * 1.15));
    });
  }, [bass, mid, high, timeMs]);

  const renderActiveReflection = () => {
    if (!activeLine || isSplit || !showReflection || activeInterlude) return null;
    const indentPx = activeLine.indent * indentSpaces * charWidth;
    const visibleTokens = getVisibleSlice(activeLine.tokens, floatChars);
    const caretLeftPx = indentPx + floatChars * charWidth;

    return (
      <div
        style={{
          position: 'absolute',
          left: stagePadLeft - cam.x,
          top: activeRowTopPx + (activeIdx * lineHeightPx - cam.y) + lineHeightPx + 4,
          height: lineHeightPx,
          whiteSpace: 'pre',
          fontFamily: FONT_STACK,
          fontSize,
          lineHeight: `${lineHeightPx}px`,
          pointerEvents: 'none',
          transform: 'scaleY(-1)',
          transformOrigin: 'center center',
          opacity: 0.24 + bass * 0.08,
          filter: 'blur(2.0px)',
          WebkitMaskImage: 'linear-gradient(to bottom, rgba(0,0,0,0) 14%, rgba(0,0,0,0.92) 100%)',
          maskImage: 'linear-gradient(to bottom, rgba(0,0,0,0) 14%, rgba(0,0,0,0.92) 100%)',
        }}
      >
        <span style={{ display: 'inline-block', width: indentPx }} />
        {renderCleanTokens({
          tokens: visibleTokens,
          line: activeLine,
          palette,
          isActive: true,
          contDist: 0,
          isCyber: isCyber || isHologram,
          isHologram,
          entranceMode,
          timeMs,
          chromaGhost: 0,
          isNeonChrome: false,
          isReflection: true,
        })}
        <div
          style={{
            position: 'absolute',
            left: caretLeftPx + 2,
            top: Math.round((lineHeightPx - fontSize * 1.12) / 2),
            width: 5,
            height: Math.round(fontSize * 1.12),
            borderRadius: 3,
            background: '#ffffff',
            opacity: caretOpacity,
            boxShadow: isCyber || isHologram
              ? '0 0 18px 4px rgba(0,246,255,0.72)'
              : '0 0 18px 4px rgba(255,180,225,0.72)',
          }}
        />
      </div>
    );
  };

  const renderLines = () => {
    const items: React.ReactNode[] = [];
    for (let idx = visibleStart; idx <= visibleEnd; idx++) {
      const line = lines[idx];
      if (!line) continue;
      const isActive = idx === activeIdx && !activeInterlude;
      const rowFloatChars = getContinuousCharProgress(line, timeMs);
      if (rowFloatChars <= 0 && !isActive) continue;

      const typed = Math.ceil(rowFloatChars);
      const baseTokens = getVisibleSlice(line.tokens, rowFloatChars);
      // Only apply glyph scramble if user explicitly opted in (default: FALSE in V3!)
      const shownTokens = isActive && fxCfg.glyphScramble
        ? applyGlyphScramble(baseTokens, line, typed, timeMs, true, fxCfg.seed)
        : baseTokens;

      const indentPx = line.indent * indentSpaces * charWidth;
      const topPx = activeRowTopPx + (idx * lineHeightPx - cam.y);
      const contDist = Math.abs(idx * lineHeightPx - cam.y) / Math.max(1, lineHeightPx);

      // Continuous floating-point DoF blur & opacity (zero frame-snap!)
      const blurPx = isSplit || contDist < 0.10 ? 0 : Math.min(5.8, (contDist - 0.10) * 1.42);
      const opacity = isSplit
        ? isActive ? 1 : Math.max(0.28, 0.85 - contDist * 0.14)
        : isActive ? 1 : Math.max(0.0, 0.88 - contDist * 0.19);

      // IDE Gutter Line Numbers smoothly fade in during Auto-Dolly zoom-out and pre-roll entry
      const rowReveal = Math.max(0, Math.min(1, (timeMs - (line.startMs - 35)) / 110));
      const numReveal = (0.10 + Math.max(0, Math.min(1, (0.97 - camPose.scale) * 2.8)) * 0.44) * rowReveal;

      let squiggleNode: React.ReactNode = null;
      let sqStartPx = indentPx;
      let sqWidthPx = Math.max(120, rowFloatChars * charWidth);
      if (line.errorSquiggleRange) {
        const [sq0, sq1] = line.errorSquiggleRange;
        sqStartPx = indentPx + sq0 * charWidth;
        const visibleEndSq = Math.min(rowFloatChars, sq1);
        if (visibleEndSq > sq0) {
          sqWidthPx = (visibleEndSq - sq0) * charWidth;
          squiggleNode = (
            <WavyErrorSquiggle
              startPx={sqStartPx}
              widthPx={sqWidthPx}
              bottomOffsetPx={Math.round(fontSize * 0.08)}
              color={isHologram ? '#ff6b4a' : '#ff4d6d'}
            />
          );
        }
      }

      const caretLeftPx = indentPx + rowFloatChars * charWidth;
      const lineLeftPx = stagePadLeft - cam.x;

      items.push(
        <div
          key={line.lineIndex}
          style={{
            position: 'absolute',
            left: lineLeftPx,
            top: topPx,
            height: lineHeightPx,
            whiteSpace: 'pre',
            fontFamily: FONT_STACK,
            fontSize,
            lineHeight: `${lineHeightPx}px`,
            opacity,
            filter: blurPx > 0.06 ? `blur(${blurPx.toFixed(2)}px)` : undefined,
            letterSpacing: '-0.015em',
          }}
        >
          {/* Optional IDE Gutter Line Number (visible when zoomed out on Auto-Dolly) */}
          {showLineNumbers && !isSplit && (
            <span
              style={{
                position: 'absolute',
                left: -Math.round(fontSize * 1.48),
                width: Math.round(fontSize * 1.12),
                textAlign: 'right',
                fontSize: Math.round(fontSize * 0.56),
                color: '#8aa0cc',
                opacity: numReveal,
                userSelect: 'none',
                pointerEvents: 'none',
              }}
            >
              {String(line.lineIndex + 1).padStart(2, '0')}
            </span>
          )}
          <span style={{ display: 'inline-block', width: indentPx }} />
          {renderCleanTokens({
            tokens: shownTokens,
            line,
            palette,
            isActive,
            contDist,
            isCyber: isCyber || isHologram,
            isHologram,
            entranceMode,
            timeMs,
            chromaGhost: fxCfg.chromaGhost,
            isNeonChrome,
            highContrastOverlay: clearOwnBg,
          })}
          {squiggleNode}
          {/* JIZURA Rule Slide: animated hairline + tick mark underneath active line */}
          {isActive && entranceMode === 'jizura-rule-slide' && rowFloatChars > 0.5 && (
            <div
              style={{
                position: 'absolute',
                left: indentPx,
                bottom: Math.round(fontSize * 0.03),
                width: Math.max(8, rowFloatChars * charWidth),
                height: 2.5,
                background: isKime
                  ? 'linear-gradient(90deg, rgba(255,77,109,0.18), #ff4d6d)'
                  : 'linear-gradient(90deg, rgba(125,207,255,0.18), #7dcfff)',
                boxShadow: isKime ? '0 0 10px #ff4d6d99' : '0 0 10px #7dcfff99',
                pointerEvents: 'none',
              }}
            >
              <div
                style={{
                  position: 'absolute',
                  right: 0,
                  top: -9,
                  width: 2.5,
                  height: 20,
                  backgroundColor: isKime ? '#ff4d6d' : '#7dcfff',
                }}
              />
            </div>
          )}
          {isActive && (
            <>
              <div
                style={{
                  position: 'absolute',
                  left: caretLeftPx + 2,
                  top: Math.round((lineHeightPx - fontSize * 1.12) / 2),
                  width: 6,
                  height: Math.round(fontSize * 1.12),
                  borderRadius: 3,
                  backgroundColor: '#ffffff',
                  opacity: caretOpacity,
                  boxShadow: isCyber || isHologram
                    ? `0 0 10px 2px #fff, 0 0 ${24 + bass * 18}px 6px rgba(0,246,255,0.86), 0 0 42px 10px rgba(255,46,151,0.38)`
                    : `0 0 10px 2px #fff, 0 0 ${22 + bass * 18}px 6px rgba(255,175,220,0.78), 0 0 ${44 + bass * 22}px 12px rgba(255,130,200,0.34)`,
                }}
              />
              {isCurrentlyTyping && fxCfg.particles > 0.08 && (
                <CaretSparksLocal
                  x={caretLeftPx + 4}
                  y={Math.round(lineHeightPx * 0.5)}
                  timeMs={timeMs}
                  accentColor={activeAccent}
                  intensity={fxCfg.particles}
                  isKime={Boolean(isKime)}
                  seed={fxCfg.seed}
                />
              )}
            </>
          )}
        </div>,
      );

      // Diegetic Target-Lock Error Card on error lines when HUD is enabled
      if (isActive && !isSplit && rowFloatChars > 0 && timeMs >= line.startMs && (line.kind === 'error' || line.errorSquiggleRange) && fxCfg.hudMode !== 'off') {
        items.push(
          <TargetLockErrorCard
            key={`${line.lineIndex}-lock`}
            line={line}
            fileName={project.meta.fileName}
            timeMs={timeMs}
            leftPx={lineLeftPx}
            topPx={topPx}
            squiggleStartPx={sqStartPx}
            squiggleWidthPx={sqWidthPx}
            lineHeightPx={lineHeightPx}
            fontSize={fontSize}
            isHologram={isHologram}
          />,
        );
      }

      // Optional 16-bit Pixel Mascot walking on top edge of active highlight bar
      if (isActive && fxCfg.mascot) {
        items.push(
          <PixelMascot
            key="mascot"
            x={lineLeftPx + caretLeftPx}
            y={topPx}
            bass={bass}
            timeMs={timeMs}
            isTyping={isCurrentlyTyping}
            isError={line.kind === 'error' || Boolean(line.errorSquiggleRange)}
            accentColor={activeAccent}
            sizePx={isSplit ? 48 : 68}
          />,
        );
      }
    }
    if (activeInterlude) {
      items.push(
        <InterludeProgressRow
          key={`interlude-${activeInterlude.startMs}`}
          interlude={activeInterlude}
          timeMs={timeMs}
          topPx={activeRowTopPx + ((activeIdx + 0.85) * lineHeightPx - cam.y)}
          leftPx={stagePadLeft - cam.x}
          indentPx={Math.max(1, activeLine?.indent || 1) * indentSpaces * charWidth}
          fontSize={fontSize}
          lineHeightPx={lineHeightPx}
          charWidth={charWidth}
          accentColor={isHologram ? '#38f8ff' : '#7ef9ff'}
          showReflection={showReflection && !isSplit}
          highContrastOverlay={clearOwnBg}
        />,
      );
    }
    return items;
  };

  // Layout 3: macOS Split Console
  if (isSplit) {
    return (
      <AbsoluteFill
        style={{
          background: clearOwnBg ? 'transparent' : 'radial-gradient(circle at 50% 25%, #11182d 0%, #05070e 75%)',
          fontFamily: FONT_STACK,
          overflow: 'hidden',
          padding: 44,
          boxSizing: 'border-box',
        }}
      >
        {hasJizuraBack && jizuraProject ? (
          <JizuraEngineCanvas
            jizuraProject={jizuraProject}
            beats={project.beats}
            width={width}
            height={height}
            timeMs={timeMs}
            layer="back"
          />
        ) : null}
        {includeAudio && audioUrl ? <Audio src={audioUrl} /> : null}
        <div
          style={{
            position: 'relative',
            zIndex: 2,
            display: 'flex',
            flexDirection: 'column',
            width: '100%',
            height: '100%',
            borderRadius: 24,
            border: '1px solid rgba(148,163,184,0.22)',
            backgroundColor: clearOwnBg ? 'rgba(10, 14, 26, 0.78)' : 'rgba(10, 14, 26, 0.94)',
            boxShadow: `0 25px 90px rgba(0,0,0,0.8), 0 0 ${35 + bass * 35}px rgba(125,207,255,0.12)`,
            overflow: 'hidden',
          }}
        >
          <div
            style={{
              height: 62,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '0 24px',
              background: 'rgba(15, 21, 38, 0.96)',
              borderBottom: '1px solid rgba(148,163,184,0.15)',
            }}
          >
            <div style={{ display: 'flex', gap: 11 }}>
              <div style={{ width: 15, height: 15, borderRadius: 99, background: '#ff5f56' }} />
              <div style={{ width: 15, height: 15, borderRadius: 99, background: '#ffbd2e' }} />
              <div style={{ width: 15, height: 15, borderRadius: 99, background: '#27c93f' }} />
            </div>
            <div style={{ color: '#94a3b8', fontSize: 22, fontWeight: 500 }}>
              {project.meta.fileName} — {project.meta.title}
            </div>
            <div style={{ color: '#7dcfff', fontSize: 19, fontWeight: 600 }}>
              {Math.round(project.meta.bpm || 120)} BPM
            </div>
          </div>

          <div style={{ position: 'relative', flex: 1, overflow: 'hidden' }}>
            <div
              style={{
                position: 'absolute',
                left: 0,
                right: 0,
                top: activeRowTopPx,
                height: lineHeightPx,
                background: 'rgba(45, 62, 120, 0.36)',
                borderTop: '1px solid rgba(125,207,255,0.22)',
                borderBottom: '1px solid rgba(125,207,255,0.22)',
              }}
            />
            {renderLines()}
          </div>

          <div
            style={{
              height: isPortrait ? 360 : 200,
              borderTop: '1px solid rgba(148,163,184,0.16)',
              background: '#060913',
              padding: '24px 36px',
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'space-between',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', color: '#64748b', fontSize: 20 }}>
              <span>TERMINAL // AUDIO_SYNC</span>
              <span style={{ color: '#39ff14' }}>● LOCKED {project.meta.verificationConfidence.toFixed(0)}%</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'flex-end', gap: 10, height: isPortrait ? 180 : 88 }}>
              {eqBars.map((val, i) => (
                <div
                  key={i}
                  style={{
                    flex: 1,
                    height: `${Math.round(val * 100)}%`,
                    borderRadius: 6,
                    background:
                      i % 3 === 0
                        ? 'linear-gradient(to top, #7dcfff, #c099ff)'
                        : i % 3 === 1
                          ? 'linear-gradient(to top, #ff757f, #ff9ee3)'
                          : 'linear-gradient(to top, #86e1fc, #ffd580)',
                    boxShadow: val > 0.6 ? '0 0 14px rgba(125,207,255,0.55)' : undefined,
                  }}
                />
              ))}
            </div>
            <div style={{ color: '#94a3b8', fontSize: 22, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              <span style={{ color: '#7dcfff' }}>&gt;</span> {activeLine?.lyricSource || project.meta.title}
            </div>
          </div>
        </div>
      </AbsoluteFill>
    );
  }

  // Full-bleed 3D Macro / Cyber / Hologram / JIZURA Kinetic Hybrid Stages
  const bgStyle = isCyber
    ? 'radial-gradient(circle at 50% 48%, #180828 0%, #05020a 72%, #020104 100%)'
    : isHologram
      ? 'radial-gradient(ellipse 92% 58% at 50% 50%, #041e2e 0%, #020b14 58%, #010408 100%)'
      : isKinetic
        ? 'radial-gradient(ellipse 95% 60% at 50% 46%, #1b1236 0%, #090614 56%, #020206 100%)'
        : 'radial-gradient(ellipse 92% 52% at 50% 46%, #0c1326 0%, #050811 54%, #010205 100%)';

  const breadcrumbTopPx = activeRowTopPx - lineHeightPx * (isTopSafe ? 3.85 : 4.55);
  const scrimGain = Math.min(1.25, Math.max(0, resolvedScrim) / 0.45);

  return (
    <AbsoluteFill
      style={{
        backgroundColor: clearOwnBg ? 'transparent' : '#010205',
        backgroundImage: clearOwnBg ? 'none' : bgStyle,
        overflow: 'hidden',
        fontFamily: FONT_STACK,
      }}
    >
      {hasJizuraBack && jizuraProject ? (
        <JizuraEngineCanvas
          jizuraProject={jizuraProject}
          beats={project.beats}
          width={width}
          height={height}
          timeMs={timeMs}
          layer="back"
        />
      ) : null}
      {includeAudio && audioUrl ? <Audio src={audioUrl} /> : null}

      {/* Upper-only feathered glass readability scrim for top-safe video overlay (0% scrim below y=34.5%) */}
      {clearOwnBg && isTopSafe && resolvedScrim > 0.02 && (
        <div
          style={{
            position: 'absolute',
            top: 0,
            left: 0,
            right: 0,
            height: '34.5%',
            background: `linear-gradient(to bottom, rgba(6, 10, 22, ${(0.58 * scrimGain).toFixed(3)}) 0%, rgba(8, 13, 28, ${(0.52 * scrimGain).toFixed(3)}) 58%, rgba(8, 13, 28, ${(0.18 * scrimGain).toFixed(3)}) 84%, rgba(8, 13, 28, 0) 100%)`,
            pointerEvents: 'none',
            zIndex: 2,
          }}
        />
      )}

      {/* Layer 1: Optional Dynamic Canvas 2D Backdrop (skipped on pure-macro-code fast path & Hybrid/transparent modes!) */}
      {!clearOwnBg && fxCfg.backdropIntensity > 0.06 && (lyricStageMode !== 'pure-macro-code' || isCyber || isHologram || isKinetic) && (
        <BackdropCanvas
          width={width}
          height={height}
          timeMs={timeMs}
          bass={bass}
          mid={mid}
          high={high}
          mode={backdropMode}
          accentColor={activeAccent}
          focusWord={activeChoreo?.focusWord || ''}
          lineNumber={activeIdx + 1}
          intensity={fxCfg.backdropIntensity}
          particles={fxCfg.particles}
          seed={fxCfg.seed}
          preset={preset}
          events={fxPlan.events}
          activeLyricWords={activeLyricWords}
          activeLineProgress={activeLineProgress}
          isKime={isKime}
        />
      )}

      {/* Layer 1.5: JIZURA Lyric Stage Background Layer (Obsidian Aura / Key-Split / Slam-Stack / Neon-Chrome) */}
      {!clearOwnBg && (
        <JizuraLyricStage
          layer="bg"
          mode={lyricStageMode}
          width={width}
          height={height}
          timeMs={timeMs}
          bass={bass}
          activeLine={activeLine}
          activeChoreo={activeChoreo}
          activeIdx={activeIdx}
          totalLines={lines.length}
          accentColor={activeAccent}
          isKime={Boolean(isKime)}
        />
      )}

      {/* Scanlines overlay for Cyberpunk & Hologram presets */}
      {(isCyber || isHologram) && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            backgroundImage: isHologram
              ? 'repeating-linear-gradient(0deg, rgba(56,248,255,0.035) 0px, rgba(56,248,255,0.035) 1.5px, transparent 1.5px, transparent 5px)'
              : 'repeating-linear-gradient(0deg, rgba(255,255,255,0.03) 0px, rgba(255,255,255,0.03) 2px, transparent 2px, transparent 6px)',
            pointerEvents: 'none',
            zIndex: 8,
          }}
        />
      )}

      {/* Layer 2 & 3: Dynamic 3D Gimbal Camera Stage + Code Lines + Reflection + Diegetic Actors */}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          perspective: '1150px',
          perspectiveOrigin: isTopSafe ? '50% 22%' : '50% 48%',
          display: isTopSafe ? 'block' : 'flex',
          alignItems: isTopSafe ? undefined : 'center',
          justifyContent: isTopSafe ? undefined : 'center',
          zIndex: 4,
        }}
      >
        <div
          style={{
            position: isTopSafe ? 'absolute' : 'relative',
            inset: isTopSafe ? 0 : undefined,
            width: isTopSafe ? '100%' : '128%',
            height: isTopSafe ? '100%' : '128%',
            left: isTopSafe ? 0 : '-8%',
            transformStyle: 'preserve-3d',
            transform: `translate3d(${camPose.offX.toFixed(2)}px, ${camPose.offY.toFixed(2)}px, 0) rotateZ(${camPose.rotZ.toFixed(3)}deg) rotateX(${camPose.rotX.toFixed(3)}deg) rotateY(${camPose.rotY.toFixed(3)}deg) skewX(${camPose.skewX.toFixed(3)}deg) scale(${camPose.scale.toFixed(4)})`,
            transformOrigin: isTopSafe ? '50% 22%' : '50% 52%',
          }}
        >
          {/* Blurred VS Code Breadcrumb Bar in Upper Focal Plane */}
          <div
            style={{
              position: 'absolute',
              left: stagePadLeft - Math.min(cam.x * 0.35, 180),
              top: breadcrumbTopPx,
              display: 'flex',
              alignItems: 'center',
              gap: 18,
              color: isHologram
                ? 'rgba(56, 248, 255, 0.72)'
                : clearOwnBg
                  ? 'rgba(220, 232, 255, 0.76)'
                  : 'rgba(180, 196, 235, 0.56)',
              fontSize: Math.round(fontSize * 0.62),
              fontWeight: 500,
              filter: isTopSafe ? 'blur(2.0px)' : 'blur(4.2px)',
              opacity: isTopSafe ? 0.62 : 0.52,
              textShadow: clearOwnBg ? '0 2px 8px rgba(2,5,14,0.88)' : undefined,
              whiteSpace: 'nowrap',
              pointerEvents: 'none',
            }}
          >
            <span>{project.meta.fileName}</span>
            <span style={{ opacity: 0.5 }}>›</span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
              <span style={{ color: isHologram ? '#ff6b4a' : '#c099ff', fontStyle: 'italic', fontWeight: 700 }}>ƒ</span>
              <span>{activeFunctionName}</span>
            </span>
          </div>

          {/* Active Line Highlight Box */}
          <div
            style={{
              position: 'absolute',
              left: '-20%',
              right: '-20%',
              top: activeRowTopPx - 2,
              height: lineHeightPx + 4,
              background: isCyber
                ? `linear-gradient(90deg, rgba(255,46,151,${0.12 + bass * 0.08}), rgba(0,246,255,${0.10 + bass * 0.07}), rgba(255,46,151,0.08))`
                : isHologram
                  ? `linear-gradient(90deg, rgba(56,248,255,${0.09 + bass * 0.08}), rgba(8,46,66,${0.62 + bass * 0.12}), rgba(255,107,74,0.08))`
                  : isKime
                    ? `linear-gradient(90deg, rgba(64,18,38,${(clearOwnBg ? 0.72 : 0.54) + bass * 0.10}), rgba(42,24,62,${(clearOwnBg ? 0.78 : 0.60) + bass * 0.10}), rgba(26,18,38,${clearOwnBg ? 0.66 : 0.44}))`
                    : `linear-gradient(90deg, rgba(16, 24, 48, ${(clearOwnBg ? 0.70 : 0.46) + bass * 0.08}) 0%, rgba(28, 40, 74, ${(clearOwnBg ? 0.78 : 0.56) + bass * 0.08}) 58%, rgba(16, 24, 48, ${clearOwnBg ? 0.66 : 0.40}) 100%)`,
              borderTop: isCyber
                ? '2px solid rgba(0,246,255,0.45)'
                : isHologram
                  ? '1.5px solid rgba(56,248,255,0.52)'
                  : isKime
                    ? '1.5px solid rgba(255,77,109,0.58)'
                    : clearOwnBg
                      ? '1.5px solid rgba(160, 195, 255, 0.42)'
                      : '1.5px solid rgba(160, 185, 255, 0.28)',
              borderBottom: isCyber
                ? '2px solid rgba(255,46,151,0.45)'
                : isHologram
                  ? '1.5px solid rgba(56,248,255,0.42)'
                  : isKime
                    ? '1.5px solid rgba(255,77,109,0.52)'
                    : clearOwnBg
                      ? '1.5px solid rgba(160, 195, 255, 0.36)'
                      : '1.5px solid rgba(160, 185, 255, 0.24)',
              boxShadow: isCyber
                ? 'inset 0 0 24px rgba(0,246,255,0.12)'
                : isHologram
                  ? '0 0 32px rgba(56,248,255,0.14), inset 0 0 18px rgba(56,248,255,0.10)'
                  : '0 0 28px rgba(4, 7, 16, 0.72), inset 0 1px 0 rgba(255,255,255,0.10)',
              pointerEvents: 'none',
            }}
          />

          {/* Glossy Floor Reflection Directly Below Active Line */}
          {renderActiveReflection()}

          {/* Scrolled & Active Code Lines + Interlude Progress Bar + Optional Actors */}
          {renderLines()}
        </div>
      </div>

      {/* Heavy Radial Top/Bottom Macro Vignette (skipped when transparentBg/clearOwnBg so background video stays bright) */}
      {!clearOwnBg && (
        <>
          <div
            style={{
              position: 'absolute',
              inset: 0,
              background: isKinetic || isHologram
                ? 'linear-gradient(to bottom, rgba(1,2,5,0.82) 0%, rgba(1,2,5,0.28) 14%, rgba(1,2,5,0.0) 30%, rgba(1,2,5,0.0) 70%, rgba(1,2,5,0.36) 82%, rgba(1,2,5,0.88) 94%, #000000 100%)'
                : 'linear-gradient(to bottom, rgba(1,2,5,0.88) 0%, rgba(1,2,5,0.44) 14%, rgba(1,2,5,0.0) 30%, rgba(1,2,5,0.0) 68%, rgba(1,2,5,0.30) 80%, rgba(1,2,5,0.86) 93%, #000000 100%)',
              pointerEvents: 'none',
              zIndex: 10,
            }}
          />
          <div
            style={{
              position: 'absolute',
              inset: 0,
              background:
                'radial-gradient(ellipse 94% 76% at 50% 48%, transparent 56%, rgba(1,2,5,0.76) 100%)',
              pointerEvents: 'none',
              zIndex: 11,
            }}
          />
        </>
      )}

      {/* Crisp JIZURA Karaoke Sweep Pill rendered above vignette (hidden in top-safe to keep lower subjects 100% clear) */}
      {!isTopSafe && (
        <JizuraLyricStage
          layer="pill"
          mode={lyricStageMode}
          width={width}
          height={height}
          timeMs={timeMs}
          bass={bass}
          activeLine={activeLine}
          activeChoreo={activeChoreo}
          activeIdx={activeIdx}
          totalLines={lines.length}
          accentColor={activeAccent}
          isKime={Boolean(isKime)}
        />
      )}

      {/* Layer 5: Optional Foreground Post-FX, Sparks, Safe-Zone HUD & Liquid Glass Lyric Pill */}
      {!isTopSafe && (fxCfg.hudMode !== 'off' || fxCfg.particles > 0.06 || fxCfg.glitchAmount > 0.05 || fxCfg.lyricPill) && (
        <ForegroundFxCanvas
          width={width}
          height={height}
          timeMs={timeMs}
          durationMs={project.meta.durationMs || 30000}
          bass={bass}
          mid={mid}
          high={high}
          bpm={project.meta.bpm || 120}
          title={project.meta.title}
          artist={project.meta.artist}
          lineIndex={activeIdx}
          totalLines={lines.length}
          caretScreenX={caretScreenX}
          caretScreenY={caretScreenY}
          isTyping={isCurrentlyTyping}
          isKime={Boolean(isKime)}
          accentColor={activeAccent}
          hudMode={fxCfg.hudMode}
          particles={fxCfg.particles}
          glitchAmount={fxCfg.glitchAmount}
          koma={fxCfg.koma}
          seed={fxCfg.seed}
          preset={preset}
          events={fxPlan.events}
          interludes={fxPlan.interludes}
          lyricPill={fxCfg.lyricPill}
          activeLine={activeLine}
        />
      )}
    </AbsoluteFill>
  );
};
