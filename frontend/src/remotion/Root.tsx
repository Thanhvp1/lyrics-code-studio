import React from 'react';
import { Composition } from 'remotion';
import { MacroCodeLyrics } from './MacroCodeLyrics';
import type { CompositionProps, ProjectData } from '../types';

const DEFAULT_PROJECT: ProjectData = {
  projectId: 'demo',
  meta: {
    title: 'Anh Chỉ Là Người Thay Thế',
    artist: 'Mr. Siro',
    fileName: 'thayThe.ts',
    functionName: 'thayThe',
    language: 'ts',
    preset: 'macro-3d-vscode',
    aspect: '9:16',
    width: 1080,
    height: 1920,
    fps: 30,
    durationMs: 12000,
    bpm: 138,
    audioFile: 'master_audio.wav',
    verificationConfidence: 96,
    verifiedLineCount: 3,
    totalLineCount: 3,
    droppedHallucinations: 0,
  },
  beats: {
    bpm: 138,
    beatsMs: [0, 435, 870, 1304, 1739, 2174, 2609],
    dropMs: [],
    fps: 30,
    bassEnvelope: Array.from({ length: 360 }, (_, i) => Math.round(25 + 65 * Math.pow(Math.abs(Math.sin(i * 0.24)), 3))),
    midEnvelope: Array.from({ length: 360 }, (_, i) => Math.round(20 + 45 * Math.abs(Math.sin(i * 0.14)))),
    highEnvelope: Array.from({ length: 360 }, (_, i) => Math.round(15 + 35 * Math.abs(Math.cos(i * 0.31)))),
  },
  lines: [
    {
      lineIndex: 0,
      kind: 'declaration',
      indent: 0,
      lyricSource: 'Anh Chỉ Là Người Thay Thế',
      rawCode: 'async function thayThe() {',
      tokens: [
        { text: 'async', type: 'keyword' },
        { text: ' ', type: 'plain' },
        { text: 'function', type: 'keyword' },
        { text: ' ', type: 'plain' },
        { text: 'thayThe', type: 'function' },
        { text: '()', type: 'bracketCyan' },
        { text: ' ', type: 'plain' },
        { text: '{', type: 'bracketGold' },
      ],
      errorSquiggleRange: null,
      charTimestampsMs: Array.from({ length: 26 }, (_, i) => 100 + i * 38),
      startMs: 100,
      endMs: 1050,
      vocalStartMs: 100,
      vocalEndMs: 1050,
      source: 'declaration',
      matchScore: 100,
    },
    {
      lineIndex: 1,
      kind: 'comment_glow',
      indent: 1,
      lyricSource: "And I can't believe in",
      rawCode: "// And I can't believe in",
      tokens: [{ text: "// And I can't believe in", type: 'commentGlow' }],
      errorSquiggleRange: null,
      charTimestampsMs: Array.from({ length: 25 }, (_, i) => 1300 + i * 70),
      startMs: 1300,
      endMs: 2980,
      vocalStartMs: 1300,
      vocalEndMs: 2980,
      source: 'reference_verified',
      matchScore: 98,
    },
    {
      lineIndex: 2,
      kind: 'error',
      indent: 1,
      lyricSource: 'Anh chỉ là người thay thế',
      rawCode: 'throw Error("người thay thế");',
      tokens: [
        { text: 'throw', type: 'keyword' },
        { text: ' ', type: 'plain' },
        { text: 'Error', type: 'identifier' },
        { text: '(', type: 'bracketCyan' },
        { text: '"người thay thế"', type: 'string' },
        { text: ')', type: 'bracketCyan' },
        { text: ';', type: 'plain' },
      ],
      errorSquiggleRange: [12, 28],
      charTimestampsMs: Array.from({ length: 30 }, (_, i) => 3400 + i * 85),
      startMs: 3400,
      endMs: 5865,
      vocalStartMs: 3400,
      vocalEndMs: 5865,
      source: 'reference_verified',
      matchScore: 97,
    },
  ],
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="MacroCodeLyrics"
      component={MacroCodeLyrics as unknown as React.FC<Record<string, unknown>>}
      durationInFrames={360}
      fps={30}
      width={1080}
      height={1920}
      defaultProps={{
        project: DEFAULT_PROJECT,
        audioUrl: null,
        includeAudio: false,
        startOffsetMs: 0,
      } satisfies CompositionProps}
      calculateMetadata={({ props }) => {
        const cp = props as unknown as CompositionProps;
        const p = cp.project || DEFAULT_PROJECT;
        const fps = p.meta.fps || 30;
        const baseWidth = p.meta.width || 1080;
        const width = cp.overlayAlphaPack ? baseWidth * 2 : baseWidth;
        const height = p.meta.height || 1920;
        const fullFrames = Math.max(30, Math.ceil((p.meta.durationMs / 1000) * fps));
        const durationFrames =
          cp.renderDurationFrames && cp.renderDurationFrames > 0
            ? Math.max(1, Math.round(cp.renderDurationFrames))
            : fullFrames;
        return {
          fps,
          width,
          height,
          durationInFrames: durationFrames,
        };
      }}
    />
  );
};
