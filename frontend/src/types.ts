export type TokenType =
  | 'keyword'
  | 'function'
  | 'identifier'
  | 'string'
  | 'commentGlow'
  | 'bracketGold'
  | 'bracketCyan'
  | 'operator'
  | 'plain';

export type PresetId =
  | 'macro-3d-vscode'
  | 'cyberpunk-terminal'
  | 'macos-split-console'
  | 'hologram-hud'
  | 'jizura-kinetic-hybrid'
  | 'neon-water-remix';

export type FxMood =
  | 'auto-dynamic'
  | 'emotional'
  | 'glitch-cyber'
  | 'pop-kinetic'
  | 'hologram-scifi'
  | 'minimal-clean';

export type CameraRigId =
  | 'slant-right'
  | 'slant-left'
  | 'arc-sweep'
  | 'windup-crash'
  | 'top-inspect'
  | 'beat-breath';

export type BackdropMode = 'aurora' | 'mesh' | 'duotone' | 'grid-rings' | 'nebula-bokeh';

export type FxHudMode = 'off' | 'safe-minimal' | 'full-telemetry';

export type CameraModeId =
  | 'congabuon-gimbal'
  | 'jizura-arc-crane'
  | 'jizura-windup-dolly'
  | 'editorial-steady'
  | 'dynamic-choreo';

export type EntranceModeId =
  | 'congabuon-flow'
  | 'jizura-caret-compose'
  | 'jizura-rise-mask'
  | 'jizura-elastic-pop'
  | 'jizura-word-slam'
  | 'jizura-rule-slide';

export type LyricStageModeId =
  | 'pure-macro-code'
  | 'jizura-karaoke-sweep'
  | 'jizura-key-split'
  | 'jizura-slam-stack'
  | 'jizura-neon-chrome';

export type RendererEngineId = 'auto' | 'seek2mp4' | 'remotion';

export type VisualModeId = 'jizura' | 'code3d' | 'hybrid';

export type VideoFxPresetId = 'neon-ktv' | 'cinematic-mv' | 'dreamy-glow' | 'cyber-club' | 'natural-clean';

export type LayoutZoneId = 'center-free-tb' | 'center-free-lr' | 'full-stage' | 'top-safe';

export type AudioPolishId = 'off' | 'live-karaoke' | 'studio-loudness';

export type DanceFxPresetId =
  | 'capcut-dreamy-slowmo'
  | 'kinetic-motion-pro'
  | 'idol-neon-focus'
  | 'cyber-saber-club'
  | 'dreamy-spotlight-slowmo'
  | 'clean-focus-pro';

export type DanceCutModeId = 'highlight' | 'full';

export type SlowMoModeId = 'off' | 'optical-flow-60fps';

export type DanceTextModeId = 'off' | 'karaoke-bottom' | 'minimal' | 'behind';

export type LineRole = 'intro' | 'narrative' | 'branch' | 'accent' | 'kime' | 'outro';

export interface FxConfig {
  mood: FxMood;
  seed: number;
  cameraMotion: number;
  backdropIntensity: number;
  chromaGhost: number;
  glitchAmount: number;
  particles: number;
  hudMode: FxHudMode;
  lyricPill: boolean;
  mascot: boolean;
  glyphScramble: boolean;
  koma: number;
  filmGrain: boolean;
  typingSfx: boolean;
  // V3 Cinema Gimbal & Clean JIZURA Lyric Controls
  cameraMode?: CameraModeId;
  entranceMode?: EntranceModeId;
  lyricStageMode?: LyricStageModeId;
  showLineNumbers?: boolean;
  showInterludeBar?: boolean;
  showReflection?: boolean;
  targetFps?: number;
  // SEEK2MP4 dual-engine controls
  renderer?: RendererEngineId;
  subframes?: number;
  // V4 JIZURA-First Unified Studio mode
  visualMode?: VisualModeId;
  // V4.2 Direct Video Overlay & Footage FX controls
  bgVideo?: boolean;
  videoFxPreset?: VideoFxPresetId;
  beatZoom?: number;
  beatFlash?: number;
  scrimAmount?: number;
  overlayGlow?: number;
  layoutZone?: LayoutZoneId;
  audioPolish?: AudioPolishId;
  // V4.5 2.5D Dance / Subject Focus FX controls
  subjectFocusMode?: boolean;
  danceFxPreset?: DanceFxPresetId;
  neonAura?: number;
  ghostTrail?: number;
  subjectSpotlight?: number;
  bgBokeh?: number;
  autoTrackCam?: boolean;
  slowMoMode?: SlowMoModeId;
  textBehindSubject?: boolean;
  danceCutMode?: DanceCutModeId;
  motionBlur?: number;
  cameraPunch?: number;
  danceTextMode?: DanceTextModeId;
  slowMoEmphasis?: number;
  slowMoLetterbox?: boolean;
  waterRipple?: number;
  snowfall?: number;
  dreamyBloom?: number;
}

export interface LineChoreography {
  lineIndex: number;
  role: LineRole;
  cameraRig: CameraRigId;
  backdropMode: BackdropMode;
  accentColor: string;
  focusWord: string;
  decorStyle: 'brackets' | 'rings' | 'waveform' | 'sparks' | 'none' | string;
  energy: number;
}

export interface FxEvent {
  timeMs: number;
  durationMs: number;
  type: 'targetLock' | 'chromaSpike' | 'bloomFlash' | 'anamorphicFlare' | 'sliceGlitch' | 'impactRing' | string;
  amp: number;
  lineIndex?: number;
}

export interface InterludeSpan {
  startMs: number;
  endMs: number;
  label: string;
}

export interface FxPlan {
  config: FxConfig;
  lineChoreo: LineChoreography[];
  events: FxEvent[];
  interludes: InterludeSpan[];
}

export interface CodeToken {
  text: string;
  type: TokenType;
}

export interface CodeLine {
  lineIndex: number;
  kind: 'declaration' | 'comment_glow' | 'error' | 'control' | 'assignment' | 'statement' | 'statement_arg' | 'closer' | string;
  indent: number;
  lyricSource: string;
  rawCode: string;
  tokens: CodeToken[];
  errorSquiggleRange: [number, number] | null;
  charTimestampsMs: number[];
  startMs: number;
  endMs: number;
  vocalStartMs: number;
  vocalEndMs: number;
  source: string;
  matchScore: number;
  locked?: boolean;
  fxLock?: boolean;
}

export interface CommentHookCard {
  author: string;
  badge?: string;
  text: string;
  timeAgo?: string;
  startMs: number;
  endMs: number;
  compact?: boolean;
}

export interface LyricCoupletSpec {
  line1: string;
  line2: string;
  startMs: number;
  endMs: number;
}

export interface ProjectMeta {
  title: string;
  artist: string;
  sourceTitle?: string;
  sourceUrl?: string | null;
  fileName: string;
  functionName: string;
  language: 'ts' | 'py' | string;
  preset: PresetId | string;
  aspect: '9:16' | '16:9' | '1:1' | string;
  width: number;
  height: number;
  fps: number;
  durationMs: number;
  bpm: number;
  audioFile: string;
  verificationConfidence: number;
  verifiedLineCount: number;
  totalLineCount: number;
  droppedHallucinations: number;
  fxConfig?: FxConfig;
  hasSourceVideo?: boolean;
  sourceVideoFile?: string | null;
  commentHooks?: CommentHookCard[];
  lyricCouplets?: LyricCoupletSpec[];
  titleLines?: string[];
  creatorBadge?: string;
  verifiedBadge?: boolean;
  backdropFile?: string | null;
  backdropUrl?: string | null;
}

export interface BeatData {
  bpm: number;
  beatsMs: number[];
  dropMs: number[];
  fps: number;
  bassEnvelope: number[];
  midEnvelope: number[];
  highEnvelope: number[];
}

export interface ProjectData {
  projectId: string;
  meta: ProjectMeta;
  beats: BeatData;
  lines: CodeLine[];
  fxPlan?: FxPlan;
  rawSegments?: Array<{
    index: number;
    start_ms: number;
    end_ms: number;
    text: string;
    raw_asr_text: string;
    source: string;
    match_score: number;
    matched_track: string;
    is_english: boolean;
  }>;
}

export interface CompositionProps {
  project: ProjectData;
  audioUrl?: string | null;
  includeAudio?: boolean;
  startOffsetMs?: number;
  presetOverride?: string;
  fxConfigOverride?: Partial<FxConfig>;
  renderDurationFrames?: number;
  transparentBg?: boolean;
  visualMode?: VisualModeId;
  jizuraProject?: Record<string, unknown> | null;
  overlayAlphaPack?: boolean;
  stageWidthOverride?: number;
  backdropUrl?: string | null;
}

export interface VerificationReport {
  language: string;
  identified_tracks: Array<{
    source: string;
    track_name: string;
    artist_name: string;
    line_count: number;
    has_synced: boolean;
    duration_sec?: number | null;
  }>;
  queries_used: string[];
  sources_queried: string[];
  overall_confidence: number;
  verified_line_count: number;
  total_line_count: number;
  dropped_hallucinations: number;
  lines: Array<{
    index: number;
    start_ms: number;
    end_ms: number;
    text: string;
    raw_asr_text: string;
    source: string;
    match_score: number;
    matched_track: string;
    is_english: boolean;
  }>;
}

export interface ExportVersionEntry {
  versionId: string;
  versionNumber: number;
  filename: string;
  relPath: string;
  snapshotPath?: string;
  createdAt: string;
  tag: string;
  note: string;
  diffSummary: string;
  sizeBytes: number;
  sizeMB: number;
  durationMs: number;
  visualMode: string;
  language: string;
  fps: number;
  preset: string;
  aspect: string;
  cameraMode: string;
  entranceMode: string;
  lyricStageMode: string;
  mood: string;
  renderEngine?: string;
  renderWallMs?: number | null;
  existsOnDisk?: boolean;
  isActive?: boolean;
  videoUrl?: string;
}

