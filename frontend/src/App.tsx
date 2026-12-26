import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Player, type PlayerRef } from '@remotion/player';
import {
  CheckCircle2,
  Code2,
  Copy,
  Dices,
  Download,
  FileAudio,
  Film,
  FolderOpen,
  Lock,
  Package,
  Play,
  RefreshCw,
  Save,
  ShieldCheck,
  Sparkles,
  Unlock,
  Upload,
} from 'lucide-react';
import { MacroCodeLyrics } from './remotion/MacroCodeLyrics';
import { DEFAULT_FX_CONFIG, MOOD_PRESETS } from './remotion/fxDirector';
import type {
  CameraModeId,
  CodeLine,
  EntranceModeId,
  ExportVersionEntry,
  FxConfig,
  FxMood,
  LineChoreography,
  LyricStageModeId,
  ProjectData,
  VerificationReport,
} from './types';

type DirectorTab = 'camera' | 'entrance' | 'lyric' | 'tune';

const CAMERA_MODES: { id: CameraModeId; label: string; tag: string; desc: string }[] = [
  { id: 'congabuon-gimbal', label: 'Gimbal @congabuon', tag: '250Hz', desc: 'Lò xo êm + Auto-Dolly' },
  { id: 'jizura-arc-crane', label: 'JIZURA Arc Crane', tag: '3D Orbit', desc: 'Lia cung tròn 3D mượt' },
  { id: 'jizura-windup-dolly', label: 'Windup Dolly', tag: 'Drop', desc: 'Hút zoom nhịp cao trào' },
  { id: 'editorial-steady', label: 'Editorial Steady', tag: 'Calm', desc: 'Trượt phẳng tinh tế' },
  { id: 'dynamic-choreo', label: 'Dynamic Choreo', tag: 'Auto', desc: 'Pha rig theo từng câu' },
];

const ENTRANCE_MODES: { id: EntranceModeId; label: string; tag: string; desc: string }[] = [
  { id: 'congabuon-flow', label: 'Smooth Flow', tag: 'Clean', desc: 'Mờ + trượt + nảy nhẹ' },
  { id: 'jizura-caret-compose', label: 'Caret Compose', tag: 'Kinetic', desc: 'Chữ kết dính đầu con trỏ' },
  { id: 'jizura-rise-mask', label: 'Rise Mask', tag: 'Mask', desc: 'Trồi lên mềm theo mặt nạ' },
  { id: 'jizura-elastic-pop', label: 'Elastic Pop', tag: 'Spring', desc: 'Đàn hồi nhẹ rõ dấu Việt' },
  { id: 'jizura-word-slam', label: 'Word Slam', tag: 'Beat', desc: 'Dập theo bass & ổn định' },
  { id: 'jizura-rule-slide', label: 'Rule Slide', tag: 'Hairline', desc: 'Thanh thước chạy dưới dòng' },
];

const LYRIC_STAGE_MODES: { id: LyricStageModeId; label: string; tag: string; desc: string }[] = [
  { id: 'pure-macro-code', label: 'Pure Macro Code', tag: 'Fast', desc: 'Tối giản đúng chất gốc' },
  { id: 'jizura-karaoke-sweep', label: 'Karaoke Sweep', tag: 'Pill', desc: 'Quét lời sáng trên vignette' },
  { id: 'jizura-key-split', label: 'Key Split', tag: 'Echo', desc: 'Chữ nền tách trên/dưới' },
  { id: 'jizura-slam-stack', label: 'Slam Stack', tag: 'Giant', desc: 'Chồng chữ lời khổng lồ mờ' },
  { id: 'jizura-neon-chrome', label: 'Neon Chrome', tag: 'Glow', desc: 'Bóng kim loại neon quét' },
];

interface PackageMeta {
  kind: string;
  filename: string;
  sizeBytes: number;
  sizeMB: number;
  sha256: string;
  downloadUrl: string;
}

interface ProjectSummary {
  projectId: string;
  title: string;
  artist: string;
  language: string;
  preset: string;
  durationMs: number;
  bpm: number;
  confidence: number;
  lineCount: number;
  hasVideo: boolean;
  versionCount?: number;
  activeVersion?: string | null;
  latestVersion?: string | null;
  activeExportFilename?: string | null;
}

interface RenderStats {
  engine: string;
  frames: number;
  durationSec: number;
  fps: number;
  workers: number;
  subframes: number;
  renderWallMs: number;
  totalWallMs: number;
  effectiveRenderFps: number;
  encoder: string;
}

interface JobState {
  job_id: string;
  type: 'analyze' | 'render';
  status: 'running' | 'done' | 'error';
  stage: string;
  progress: number;
  message: string;
  project_id?: string;
  video_url?: string;
  version_id?: string;
  export_filename?: string;
  render_stats?: RenderStats;
  error?: string;
}

function fmtMs(ms: number): string {
  const s = Math.max(0, ms / 1000);
  const m = Math.floor(s / 60);
  const r = s - m * 60;
  return `${String(m).padStart(2, '0')}:${r.toFixed(2).padStart(5, '0')}`;
}

export const App: React.FC = () => {
  const playerRef = useRef<PlayerRef>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [project, setProject] = useState<ProjectData | null>(null);
  const [report, setReport] = useState<VerificationReport | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [versions, setVersions] = useState<ExportVersionEntry[]>([]);
  const [activeVersion, setActiveVersion] = useState<string | null>(null);
  const [versionTag, setVersionTag] = useState<string>('');
  const [versionNote, setVersionNote] = useState<string>('');
  const [preset, setPreset] = useState<string>('macro-3d-vscode');
  const [lang, setLang] = useState<string>('ts');
  const [aspect, setAspect] = useState<string>('9:16');
  const [inputUrl, setInputUrl] = useState('');
  const [trimStart, setTrimStart] = useState<string>('0');
  const [trimDuration, setTrimDuration] = useState<string>('0');
  const [manualLyrics, setManualLyrics] = useState('');
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [skipSep, setSkipSep] = useState(false);
  const [activeJob, setActiveJob] = useState<JobState | null>(null);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string>('');
  const [currentLineIdx, setCurrentLineIdx] = useState<number>(0);
  const [directorTab, setDirectorTab] = useState<DirectorTab>('camera');
  const [fxConfig, setFxConfig] = useState<FxConfig>(DEFAULT_FX_CONFIG);
  const [packages, setPackages] = useState<{ source?: PackageMeta; full?: PackageMeta }>({});

  const loadProjects = async (autoSelectFirst = false) => {
    const res = await fetch('/api/projects');
    if (!res.ok) return;
    const list: ProjectSummary[] = await res.json();
    setProjects(list);
    if (autoSelectFirst && !selectedId && list.length > 0) {
      await openProject(list[0].projectId);
    }
  };

  const loadPackages = async () => {
    try {
      const res = await fetch('/api/packages');
      if (!res.ok) return;
      const data = await res.json();
      if (data?.packages) setPackages(data.packages);
    } catch {
      // ignore if manifest unavailable
    }
  };

  const openProject = async (id: string) => {
    setSelectedId(id);
    const res = await fetch(`/api/projects/${id}`);
    if (!res.ok) return;
    const data = await res.json();
    setProject(data.project);
    setReport(data.report || null);
    setAudioUrl(data.audioUrl || null);
    setVideoUrl(data.videoUrl || null);
    setVersions(Array.isArray(data.versions) ? data.versions : []);
    setActiveVersion(data.activeVersion || null);
    setPreset(data.project.meta.preset || 'macro-3d-vscode');
    setLang(data.project.meta.language || 'ts');
    setAspect(data.project.meta.aspect || '9:16');
    const mergedCfg: FxConfig = {
      ...DEFAULT_FX_CONFIG,
      ...(data.project.meta.fxConfig || {}),
    };
    if (!mergedCfg.targetFps) {
      mergedCfg.targetFps = data.project.meta.fps || 60;
    }
    setFxConfig(mergedCfg);
    setCurrentLineIdx(0);
    setStatusMsg('');
  };

  const handleActivateVersion = async (vid: string) => {
    if (!project) return;
    const res = await fetch(`/api/projects/${project.projectId}/versions/${encodeURIComponent(vid)}/activate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ restoreConfig: false }),
    });
    if (!res.ok) return;
    const data = await res.json();
    setVersions(Array.isArray(data.versions) ? data.versions : []);
    setActiveVersion(data.activeVersion || null);
    setVideoUrl(`/api/projects/${project.projectId}/video?t=${Date.now()}`);
    await loadProjects(false);
    setStatusMsg(`Active version set to ${vid}`);
  };

  useEffect(() => {
    void loadProjects(true);
    void loadPackages();
  }, []);

  // Poll running jobs
  useEffect(() => {
    if (!activeJob || activeJob.status !== 'running') return;
    const timer = window.setInterval(async () => {
      const res = await fetch(`/api/jobs/${activeJob.job_id}`);
      if (!res.ok) return;
      const job: JobState = await res.json();
      setActiveJob(job);
      if (job.status === 'done') {
        await loadProjects(false);
        if (job.project_id) {
          await openProject(job.project_id);
        }
        if (job.video_url) {
          setVideoUrl(`${job.video_url}?t=${Date.now()}`);
          setVersionNote('');
          setStatusMsg(job.version_id ? `Saved ${job.version_id}: ${job.export_filename || 'output.mp4'}` : 'MP4 rendered and ready for download!');
        }
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [activeJob]);

  const handleAnalyze = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputUrl.trim() && !uploadFile) return;
    const fd = new FormData();
    fd.append('url', inputUrl.trim());
    fd.append('lang', lang);
    fd.append('preset', preset);
    fd.append('aspect', aspect);
    fd.append('fps', String(fxConfig.targetFps || 60));
    fd.append('trim_start', String(Math.max(0, Number(trimStart) || 0)));
    fd.append('trim_duration', String(Math.max(0, Number(trimDuration) || 0)));
    fd.append('manual_lyrics', manualLyrics);
    fd.append('skip_separation', String(skipSep));
    if (uploadFile) fd.append('file', uploadFile);

    const res = await fetch('/api/projects/analyze', { method: 'POST', body: fd });
    if (!res.ok) {
      const err = await res.text();
      setStatusMsg(`Error: ${err}`);
      return;
    }
    const { job_id, project_id } = await res.json();
    setActiveJob({
      job_id,
      type: 'analyze',
      status: 'running',
      stage: 'queued',
      progress: 4,
      message: 'Queued analysis pipeline...',
      project_id,
    });
    setInputUrl('');
    setUploadFile(null);
  };

  const handleSave = async () => {
    if (!project) return;
    setSaving(true);
    try {
      const targetFps = fxConfig.targetFps || project.meta.fps || 60;
      const updated: ProjectData = {
        ...project,
        meta: { ...project.meta, preset, language: lang, aspect, fps: targetFps, fxConfig },
        fxPlan: project.fxPlan ? { ...project.fxPlan, config: fxConfig } : undefined,
      };
      const res = await fetch(`/api/projects/${project.projectId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(updated),
      });
      if (res.ok) {
        const data = await res.json();
        setProject(data.project);
        setStatusMsg('Đã lưu chỉnh sửa, cấu hình V3 & highlight cú pháp!');
      }
    } finally {
      setSaving(false);
    }
  };

  const handleOmakase = async (nextMood?: FxMood) => {
    if (!project) return;
    const moodToUse = nextMood || fxConfig.mood;
    setSaving(true);
    try {
      const res = await fetch(`/api/projects/${project.projectId}/omakase`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mood: moodToUse, fxConfig: { ...fxConfig, mood: moodToUse } }),
      });
      if (res.ok) {
        const data = await res.json();
        setProject(data.project);
        if (data.project.meta.fxConfig) {
          setFxConfig({ ...DEFAULT_FX_CONFIG, ...data.project.meta.fxConfig });
        }
        setStatusMsg(`Omakase shuffled (${moodToUse} · seed ${data.project.meta.fxConfig?.seed})`);
      }
    } finally {
      setSaving(false);
    }
  };

  const handleMoodChange = (nextMood: FxMood) => {
    const p = MOOD_PRESETS[nextMood];
    const nextCfg: FxConfig = {
      ...fxConfig,
      mood: nextMood,
      cameraMotion: p.cameraMotion,
      backdropIntensity: p.backdropIntensity,
      chromaGhost: p.chromaGhost,
      glitchAmount: p.glitchAmount,
      particles: p.particles,
      hudMode: p.hudMode,
      mascot: p.mascot,
      glyphScramble: p.glyphScramble,
      koma: p.koma,
    };
    setFxConfig(nextCfg);
    if (nextMood === 'hologram-scifi') setPreset('hologram-hud');
    else if (nextMood === 'pop-kinetic') setPreset('jizura-kinetic-hybrid');
    void handleOmakase(nextMood);
  };

  const handleRetranspile = async (nextLang = lang, nextPreset = preset, nextAspect = aspect) => {
    if (!project) return;
    setSaving(true);
    try {
      const res = await fetch(`/api/projects/${project.projectId}/retranspile`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lang: nextLang, preset: nextPreset, aspect: nextAspect }),
      });
      if (res.ok) {
        const data = await res.json();
        setProject(data.project);
        setLang(nextLang);
        setPreset(nextPreset);
        setAspect(nextAspect);
        setStatusMsg(`Re-transpiled as ${nextLang.toUpperCase()} (${nextPreset})`);
      }
    } finally {
      setSaving(false);
    }
  };

  const handleCopyConfig = async () => {
    const payload = {
      projectId: project?.projectId || null,
      preset,
      aspect,
      lang,
      fps: fxConfig.targetFps || project?.meta.fps || 60,
      fxConfig,
    };
    const text = JSON.stringify(payload, null, 2);
    try {
      await navigator.clipboard.writeText(text);
      setStatusMsg('Đã copy cấu hình V3 JSON vào clipboard!');
    } catch {
      setStatusMsg('Không copy được tự động — xem console JSON.');
      console.log('V3 Config:', text);
    }
    try {
      await fetch('/api/director/selection', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: text,
      });
    } catch {
      // non-fatal
    }
  };

  const handleRender = async () => {
    if (!project) return;
    await handleSave();
    const targetFps = fxConfig.targetFps || project.meta.fps || 60;
    const selectionPayload = {
      projectId: project.projectId,
      preset,
      aspect,
      lang,
      fps: targetFps,
      fxConfig,
      updatedAt: new Date().toISOString(),
    };
    try {
      await fetch('/api/director/selection', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(selectionPayload),
      });
    } catch {
      // keep render flowing even if selection snapshot fails
    }

    const activeRenderer = fxConfig.renderer || 'seek2mp4';
    const activeSubframes = fxConfig.subframes || 1;
    const res = await fetch(`/api/projects/${project.projectId}/render`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        preset,
        aspect,
        fps: targetFps,
        mood: fxConfig.mood,
        seed: fxConfig.seed,
        cameraMode: fxConfig.cameraMode || 'congabuon-gimbal',
        entranceMode: fxConfig.entranceMode || 'congabuon-flow',
        lyricStageMode: fxConfig.lyricStageMode || 'pure-macro-code',
        showLineNumbers: fxConfig.showLineNumbers ?? true,
        showInterludeBar: fxConfig.showInterludeBar ?? true,
        showReflection: fxConfig.showReflection ?? true,
        mascot: fxConfig.mascot,
        lyricPill: fxConfig.lyricPill,
        typingSfx: fxConfig.typingSfx,
        filmGrain: fxConfig.filmGrain,
        renderer: activeRenderer,
        subframes: activeSubframes,
        versionTag: versionTag.trim() || null,
        versionNote: versionNote.trim() || '',
      }),
    });
    if (!res.ok) {
      setStatusMsg('Failed to trigger MP4 render');
      return;
    }
    const { job_id } = await res.json();
    setActiveJob({
      job_id,
      type: 'render',
      status: 'running',
      stage: 'bundling',
      progress: 6,
      message: `Starting ${activeRenderer.toUpperCase()} renderer (${targetFps}fps)...`,
      project_id: project.projectId,
    });
  };

  const updateLine = (idx: number, patch: Partial<CodeLine>) => {
    if (!project) return;
    const nextLines = project.lines.map((ln, i) => (i === idx ? { ...ln, ...patch } : ln));
    setProject({ ...project, lines: nextLines });
  };

  const shiftLineTiming = (idx: number, deltaMs: number) => {
    if (!project) return;
    const ln = project.lines[idx];
    if (!ln) return;
    const shifted = ln.charTimestampsMs.map((t) => Math.max(0, t + deltaMs));
    updateLine(idx, {
      charTimestampsMs: shifted,
      startMs: shifted[0] ?? Math.max(0, ln.startMs + deltaMs),
      endMs: shifted[shifted.length - 1] ?? Math.max(0, ln.endMs + deltaMs),
    });
  };

  const toggleErrorSquiggle = (idx: number) => {
    if (!project) return;
    const ln = project.lines[idx];
    if (!ln) return;
    if (ln.errorSquiggleRange) {
      updateLine(idx, { errorSquiggleRange: null });
    } else {
      const q0 = ln.rawCode.indexOf('"');
      const q1 = ln.rawCode.lastIndexOf('"');
      const range: [number, number] = q0 >= 0 && q1 > q0 ? [q0, q1 + 1] : [0, ln.rawCode.length];
      updateLine(idx, { errorSquiggleRange: range });
    }
  };

  const activePreviewFps = fxConfig.targetFps || project?.meta.fps || 60;

  const seekToLine = (ln: CodeLine, idx: number) => {
    setCurrentLineIdx(idx);
    const midStart = Math.min(ln.endMs, ln.startMs + Math.min(260, Math.max(80, Math.round((ln.endMs - ln.startMs) * 0.25))));
    const targetFrame = Math.max(0, Math.round((midStart / 1000) * activePreviewFps));
    playerRef.current?.seekTo(targetFrame);
  };

  const dims = useMemo(() => {
    if (aspect === '16:9') return { w: 1920, h: 1080, previewW: 480, previewH: 270 };
    if (aspect === '1:1') return { w: 1080, h: 1080, previewW: 340, previewH: 340 };
    return { w: 1080, h: 1920, previewW: 248, previewH: 441 };
  }, [aspect]);

  const durationInFrames = useMemo(() => {
    if (!project) return 300;
    return Math.max(30, Math.ceil((project.meta.durationMs / 1000) * activePreviewFps));
  }, [project, activePreviewFps]);

  const choreoMap = useMemo(() => {
    const m = new Map<number, LineChoreography>();
    for (const c of project?.fxPlan?.lineChoreo || []) m.set(c.lineIndex, c);
    return m;
  }, [project?.fxPlan]);

  return (
    <div className="studio-shell">
      {/* Top Bar */}
      <header className="topbar">
        <div className="brand">
          <div className="brand-badge">{'{}'}</div>
          <span>Lyrics Code Studio</span>
          <span className="pill pink">FX V3 · GIMBAL 60FPS</span>
        </div>
        <div className="topbar-meta">
          {project && (
            <>
              <span className="pill ok">
                <ShieldCheck size={12} /> {project.meta.verificationConfidence.toFixed(0)}% Lyric Verified
              </span>
              <span className="pill">{Math.round(project.meta.bpm)} BPM</span>
              <span className="pill">{project.meta.fileName}</span>
            </>
          )}
          {videoUrl && (
            <a href={videoUrl} download className="btn sm cyan">
              <Download size={12} /> Download MP4
            </a>
          )}
          <a href="/api/download/source" download className="btn sm" title="Tải gói mã nguồn nhẹ portable (.zip) kèm launcher tự cài">
            <Package size={12} /> Source Nhẹ{packages.source ? ` (${packages.source.sizeMB.toFixed(1)} MB)` : ' (.zip)'}
          </a>
          <a href="/api/download/full" download className="btn sm" title="Tải gói đầy đủ chạy local trên laptop (.zip) kèm 5 video demo & audio">
            <Package size={12} /> Full Local + 5 Demos{packages.full ? ` (${packages.full.sizeMB.toFixed(0)} MB)` : ' (.zip)'}
          </a>
        </div>
      </header>

      <div className="workspace">
        {/* Left Sidebar: New Song + Projects + Lyric Verification */}
        <aside className="panel">
          <div className="panel-section">
            <h3 className="section-title"><Sparkles size={13} /> New Lyrics Code Video</h3>
            <form onSubmit={handleAnalyze}>
              <div className="field">
                <label>Music / Video URL (TikTok, YouTube, SoundCloud...)</label>
                <input
                  type="text"
                  placeholder="https://vt.tiktok.com/..."
                  value={inputUrl}
                  onChange={(e) => setInputUrl(e.target.value)}
                />
              </div>
              <div className="field">
                <label>Or Upload Audio / Video File</label>
                <label className="btn sm" style={{ width: '100%', justifyContent: 'flex-start' }}>
                  <Upload size={12} />
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {uploadFile ? uploadFile.name : 'Choose MP3 / WAV / MP4...'}
                  </span>
                  <input
                    type="file"
                    accept="audio/*,video/*"
                    style={{ display: 'none' }}
                    onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                  />
                </label>
              </div>
              <div className="row-2">
                <div className="field">
                  <label>Code Language</label>
                  <select value={lang} onChange={(e) => setLang(e.target.value)}>
                    <option value="ts">TypeScript (.ts)</option>
                    <option value="py">Python (.py)</option>
                  </select>
                </div>
                <div className="field">
                  <label>Aspect Ratio</label>
                  <select value={aspect} onChange={(e) => setAspect(e.target.value)}>
                    <option value="9:16">9:16 (TikTok)</option>
                    <option value="16:9">16:9 (YouTube)</option>
                    <option value="1:1">1:1 (Square)</option>
                  </select>
                </div>
              </div>
              <div className="row-2">
                <div className="field">
                  <label>Trim Start (s)</label>
                  <input
                    type="number"
                    min={0}
                    step={0.5}
                    value={trimStart}
                    onChange={(e) => setTrimStart(e.target.value)}
                    placeholder="0"
                  />
                </div>
                <div className="field">
                  <label>Duration (s, 0=full)</label>
                  <input
                    type="number"
                    min={0}
                    step={0.5}
                    value={trimDuration}
                    onChange={(e) => setTrimDuration(e.target.value)}
                    placeholder="0"
                  />
                </div>
              </div>
              <div className="field">
                <label>Optional Override Lyrics (.txt / .lrc text)</label>
                <textarea
                  rows={2}
                  placeholder="Leave blank to auto-extract & verify via LRCLIB / iTunes..."
                  value={manualLyrics}
                  onChange={(e) => setManualLyrics(e.target.value)}
                />
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: '#a5b4cf', marginBottom: 10, cursor: 'pointer' }}>
                <input type="checkbox" checked={skipSep} onChange={(e) => setSkipSep(e.target.checked)} />
                Fast mode (skip Demucs vocal isolation)
              </label>
              <button
                type="submit"
                className="btn primary"
                style={{ width: '100%' }}
                disabled={activeJob?.status === 'running' || (!inputUrl.trim() && !uploadFile)}
              >
                <FileAudio size={13} /> Analyze, Verify & Transpile
              </button>
            </form>

            {activeJob && (
              <div style={{ marginTop: 10, padding: 10, borderRadius: 8, background: '#05070e', border: '1px solid rgba(148,163,210,0.2)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, fontFamily: 'var(--mono)' }}>
                  <span style={{ color: activeJob.status === 'error' ? '#ff5370' : '#7dcfff' }}>
                    {activeJob.stage.toUpperCase()}
                  </span>
                  <span>{activeJob.progress}%</span>
                </div>
                <div className="progress-bar">
                  <div style={{ width: `${activeJob.progress}%` }} />
                </div>
                <div style={{ fontSize: 11, color: '#a5b4cf', marginTop: 6 }}>{activeJob.message}</div>
                {activeJob.render_stats && (
                  <div style={{ marginTop: 6, padding: '4px 6px', borderRadius: 6, background: 'rgba(125,207,255,0.08)', border: '1px solid rgba(125,207,255,0.25)', fontSize: 10, fontFamily: 'var(--mono)', color: '#7dcfff' }}>
                    ⚡ {activeJob.render_stats.engine.toUpperCase()} · {(activeJob.render_stats.totalWallMs / 1000).toFixed(1)}s · {activeJob.render_stats.effectiveRenderFps} fps · {activeJob.render_stats.workers}w · {activeJob.render_stats.encoder}
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="panel-section">
            <h3 className="section-title"><FolderOpen size={13} /> Projects ({projects.length})</h3>
            {projects.length === 0 ? (
              <div style={{ fontSize: 11, color: '#64748b' }}>No projects yet. Paste a link above or run <code>./lcs build</code>.</div>
            ) : (
              projects.map((p) => (
                <div
                  key={p.projectId}
                  className={`project-item ${p.projectId === selectedId ? 'active' : ''}`}
                  onClick={() => void openProject(p.projectId)}
                >
                  <div className="title">{p.title}</div>
                  <div className="sub">
                    <span>{p.language.toUpperCase()} · {Math.round(p.bpm)} BPM · {p.lineCount} lines</span>
                    <span style={{ color: p.hasVideo ? '#4ade80' : '#a5b4cf' }}>
                      {p.hasVideo
                        ? p.activeVersion
                          ? `MP4 · ${p.activeVersion}${(p.versionCount || 0) > 1 ? ` (${p.versionCount})` : ''}`
                          : 'MP4 ✓'
                        : `${p.confidence.toFixed(0)}%`}
                    </span>
                  </div>
                </div>
              ))
            )}
          </div>

          {report && (
            <div className="panel-section">
              <h3 className="section-title"><ShieldCheck size={13} /> Lyric Verification Report</h3>
              <div className="verify-box">
                <div className="verify-stat">
                  <span>Confidence</span>
                  <strong style={{ color: '#4ade80' }}>{report.overall_confidence.toFixed(1)}%</strong>
                </div>
                <div className="verify-stat">
                  <span>Matched Lines</span>
                  <strong>{report.verified_line_count} / {report.total_line_count}</strong>
                </div>
                <div className="verify-stat">
                  <span>Hallucinations Filtered</span>
                  <strong>{report.dropped_hallucinations}</strong>
                </div>
                <div className="verify-stat">
                  <span>Sources</span>
                  <strong>{report.sources_queried.join(', ') || 'ASR'}</strong>
                </div>
                {report.identified_tracks.length > 0 && (
                  <div style={{ marginTop: 8, paddingTop: 8, borderTop: '1px solid rgba(148,163,210,0.12)' }}>
                    <div style={{ fontSize: 10, color: '#64748b', marginBottom: 4 }}>IDENTIFIED CANONICAL TRACK(S):</div>
                    {report.identified_tracks.map((t, i) => (
                      <div key={i} style={{ color: '#ffc777', fontWeight: 600, fontSize: 11 }}>
                        <CheckCircle2 size={11} style={{ display: 'inline', marginRight: 4, verticalAlign: -1 }} />
                        {t.track_name} — {t.artist_name} ({t.source})
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="panel-section">
            <h3 className="section-title"><Package size={13} /> Download Portable Tool</h3>
            <div style={{ fontSize: 11, color: '#a5b4cf', lineHeight: 1.45, marginBottom: 8 }}>
              Cross-platform (<strong>Windows / macOS / Linux / Docker</strong>) with 1-click installers (<code>setup.bat</code> / <code>setup.sh</code>).
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              <a href="/api/download/source" download className="btn sm" style={{ width: '100%', justifyContent: 'space-between' }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <Download size={12} /> Source Code (.zip)
                </span>
                <span style={{ fontFamily: 'var(--mono)', fontSize: 10, color: '#7dcfff' }}>
                  {packages.source ? `${packages.source.sizeMB.toFixed(1)} MB` : '~1 MB'}
                </span>
              </a>
              <a href="/api/download/full" download className="btn sm cyan" style={{ width: '100%', justifyContent: 'space-between' }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <Download size={12} /> Full + 3 Demos (.zip)
                </span>
                <span style={{ fontFamily: 'var(--mono)', fontSize: 10 }}>
                  {packages.full ? `${packages.full.sizeMB.toFixed(1)} MB` : 'Full'}
                </span>
              </a>
            </div>
          </div>
        </aside>

        {/* Center Stage: Live Remotion Player + FX Director V2 */}
        <main className="stage-center">
          {project ? (
            <>
              <div className="player-frame" style={{ width: dims.previewW, height: dims.previewH }}>
                <Player
                  ref={playerRef}
                  component={MacroCodeLyrics as unknown as React.FC<Record<string, unknown>>}
                  inputProps={{
                    project,
                    audioUrl,
                    includeAudio: Boolean(audioUrl),
                    startOffsetMs: 0,
                    presetOverride: preset,
                    fxConfigOverride: fxConfig,
                  }}
                  durationInFrames={durationInFrames}
                  fps={activePreviewFps}
                  compositionWidth={dims.w}
                  compositionHeight={dims.h}
                  style={{ width: dims.previewW, height: dims.previewH }}
                  controls
                  autoPlay={false}
                />
              </div>

              <div className="player-toolbar">
                <select
                  value={preset}
                  onChange={(e) => setPreset(e.target.value)}
                  style={{ width: 185, padding: '5px 8px', fontSize: 11 }}
                >
                  <option value="macro-3d-vscode">3D Macro VS Code</option>
                  <option value="cyberpunk-terminal">Cyberpunk Terminal</option>
                  <option value="macos-split-console">macOS Split Console</option>
                  <option value="hologram-hud">Sci-Fi Hologram HUD</option>
                  <option value="jizura-kinetic-hybrid">JIZURA Kinetic Hybrid</option>
                  <option value="neon-water-remix">Neon Water Remix (Mặt Nước)</option>
                </select>
                <button
                  className="btn sm"
                  onClick={() => void handleRetranspile(lang === 'ts' ? 'py' : 'ts', preset, aspect)}
                  disabled={saving}
                >
                  <RefreshCw size={11} /> {lang === 'ts' ? 'Python' : 'TypeScript'}
                </button>
                <button className="btn sm" onClick={() => void handleSave()} disabled={saving}>
                  <Save size={11} /> Lưu
                </button>
                <span className="pill ok" style={{ fontSize: 10, padding: '3px 8px' }}>
                  {activePreviewFps} FPS
                </span>
              </div>

              {/* Studio V3 Interactive 4-Tab Visual Workbench */}
              <div className="workbench-v3">
                <div className="wb-header">
                  <span className="fx-title">🎬 Studio V3 Workbench</span>
                  <select
                    value={fxConfig.mood}
                    onChange={(e) => handleMoodChange(e.target.value as FxMood)}
                    style={{ width: 148, padding: '4px 8px', fontSize: 11 }}
                  >
                    <option value="auto-dynamic">Auto-Dynamic</option>
                    <option value="emotional">Emotional Aurora</option>
                    <option value="glitch-cyber">Glitch Cyber</option>
                    <option value="pop-kinetic">Pop Kinetic</option>
                    <option value="hologram-scifi">Hologram Sci-Fi</option>
                    <option value="minimal-clean">Minimal Clean</option>
                  </select>
                  <button className="btn sm cyan" onClick={() => void handleOmakase()} disabled={saving}>
                    <Dices size={12} /> Omakase
                  </button>
                </div>

                <div className="wb-tabs" role="tablist">
                  <button
                    type="button"
                    role="tab"
                    className={`wb-tab ${directorTab === 'camera' ? 'active' : ''}`}
                    onClick={() => setDirectorTab('camera')}
                  >
                    🎥 Lia Cam
                  </button>
                  <button
                    type="button"
                    role="tab"
                    className={`wb-tab ${directorTab === 'entrance' ? 'active' : ''}`}
                    onClick={() => setDirectorTab('entrance')}
                  >
                    ✨ Chữ Hiện
                  </button>
                  <button
                    type="button"
                    role="tab"
                    className={`wb-tab ${directorTab === 'lyric' ? 'active' : ''}`}
                    onClick={() => setDirectorTab('lyric')}
                  >
                    🎵 Lyrics JIZURA
                  </button>
                  <button
                    type="button"
                    role="tab"
                    className={`wb-tab ${directorTab === 'tune' ? 'active' : ''}`}
                    onClick={() => setDirectorTab('tune')}
                  >
                    ⚙️ Tinh chỉnh
                  </button>
                </div>

                {directorTab === 'camera' && (
                  <div className="wb-cards">
                    {CAMERA_MODES.map((m) => {
                      const selected = (fxConfig.cameraMode || 'congabuon-gimbal') === m.id;
                      return (
                        <button
                          key={m.id}
                          type="button"
                          className={`wb-card ${selected ? 'selected' : ''}`}
                          onClick={() => setFxConfig({ ...fxConfig, cameraMode: m.id })}
                        >
                          <div className="wb-card-top">
                            <span className="wb-card-title">{m.label}</span>
                            <span className="wb-card-tag">{m.tag}</span>
                          </div>
                          <span className="wb-card-desc">{m.desc}</span>
                        </button>
                      );
                    })}
                  </div>
                )}

                {directorTab === 'entrance' && (
                  <div className="wb-cards cols-6">
                    {ENTRANCE_MODES.map((m) => {
                      const selected = (fxConfig.entranceMode || 'congabuon-flow') === m.id;
                      return (
                        <button
                          key={m.id}
                          type="button"
                          className={`wb-card ${selected ? 'selected' : ''}`}
                          onClick={() => setFxConfig({ ...fxConfig, entranceMode: m.id })}
                        >
                          <div className="wb-card-top">
                            <span className="wb-card-title">{m.label}</span>
                            <span className="wb-card-tag">{m.tag}</span>
                          </div>
                          <span className="wb-card-desc">{m.desc}</span>
                        </button>
                      );
                    })}
                  </div>
                )}

                {directorTab === 'lyric' && (
                  <div className="wb-cards">
                    {LYRIC_STAGE_MODES.map((m) => {
                      const selected = (fxConfig.lyricStageMode || 'pure-macro-code') === m.id;
                      return (
                        <button
                          key={m.id}
                          type="button"
                          className={`wb-card ${selected ? 'selected' : ''}`}
                          onClick={() => setFxConfig({ ...fxConfig, lyricStageMode: m.id })}
                        >
                          <div className="wb-card-top">
                            <span className="wb-card-title">{m.label}</span>
                            <span className="wb-card-tag">{m.tag}</span>
                          </div>
                          <span className="wb-card-desc">{m.desc}</span>
                        </button>
                      );
                    })}
                  </div>
                )}

                {directorTab === 'tune' && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
                    <div className="wb-tune-row">
                      <div className="seg-group" aria-label="Render Engine">
                        <button
                          type="button"
                          className={`seg-btn ${(fxConfig.renderer || 'seek2mp4') === 'seek2mp4' ? 'active' : ''}`}
                          onClick={() => setFxConfig({ ...fxConfig, renderer: 'seek2mp4' })}
                        >
                          ⚡ SEEK2MP4
                        </button>
                        <button
                          type="button"
                          className={`seg-btn ${fxConfig.renderer === 'remotion' ? 'active' : ''}`}
                          onClick={() => setFxConfig({ ...fxConfig, renderer: 'remotion' })}
                        >
                          🎬 Remotion
                        </button>
                      </div>
                      {(fxConfig.renderer || 'seek2mp4') !== 'remotion' && (
                        <div className="seg-group" aria-label="Shutter Motion Blur">
                          {[1, 2, 4].map((sf) => (
                            <button
                              key={sf}
                              type="button"
                              className={`seg-btn ${(fxConfig.subframes || 1) === sf ? 'active' : ''}`}
                              onClick={() => setFxConfig({ ...fxConfig, subframes: sf })}
                            >
                              {sf === 1 ? 'Blur Off' : `Blur ${sf}×`}
                            </button>
                          ))}
                        </div>
                      )}
                      <div className="seg-group" aria-label="Target FPS">
                        <button
                          type="button"
                          className={`seg-btn ${activePreviewFps === 60 ? 'active' : ''}`}
                          onClick={() => setFxConfig({ ...fxConfig, targetFps: 60 })}
                        >
                          60 FPS
                        </button>
                        <button
                          type="button"
                          className={`seg-btn ${activePreviewFps === 30 ? 'active' : ''}`}
                          onClick={() => setFxConfig({ ...fxConfig, targetFps: 30 })}
                        >
                          30 FPS
                        </button>
                      </div>
                      <button
                        type="button"
                        className={`chip ${(fxConfig.showLineNumbers ?? true) ? 'on' : ''}`}
                        onClick={() => setFxConfig({ ...fxConfig, showLineNumbers: !(fxConfig.showLineNumbers ?? true) })}
                      >
                        # Số dòng IDE
                      </button>
                      <button
                        type="button"
                        className={`chip ${(fxConfig.showInterludeBar ?? true) ? 'on' : ''}`}
                        onClick={() => setFxConfig({ ...fxConfig, showInterludeBar: !(fxConfig.showInterludeBar ?? true) })}
                      >
                        ▮ Thanh [■■■■]
                      </button>
                      <button
                        type="button"
                        className={`chip ${(fxConfig.showReflection ?? true) ? 'on' : ''}`}
                        onClick={() => setFxConfig({ ...fxConfig, showReflection: !(fxConfig.showReflection ?? true) })}
                      >
                        🪞 Mặt gương
                      </button>
                      <button
                        type="button"
                        className={`chip ${fxConfig.hudMode !== 'off' ? 'on' : ''}`}
                        onClick={() =>
                          setFxConfig({
                            ...fxConfig,
                            hudMode: fxConfig.hudMode === 'off' ? 'safe-minimal' : fxConfig.hudMode === 'safe-minimal' ? 'full-telemetry' : 'off',
                          })
                        }
                      >
                        🎯 HUD: {fxConfig.hudMode === 'off' ? 'OFF' : fxConfig.hudMode === 'full-telemetry' ? 'FULL' : 'SAFE'}
                      </button>
                      <button
                        type="button"
                        className={`chip ${fxConfig.mascot ? 'on' : ''}`}
                        onClick={() => setFxConfig({ ...fxConfig, mascot: !fxConfig.mascot })}
                      >
                        👾 Mascot
                      </button>
                      <button
                        type="button"
                        className={`chip ${fxConfig.lyricPill ? 'on' : ''}`}
                        onClick={() => setFxConfig({ ...fxConfig, lyricPill: !fxConfig.lyricPill })}
                      >
                        💬 Lyric Pill
                      </button>
                      <button
                        type="button"
                        className={`chip ${fxConfig.typingSfx ? 'on' : ''}`}
                        onClick={() => setFxConfig({ ...fxConfig, typingSfx: !fxConfig.typingSfx })}
                      >
                        ⌨️ Key SFX
                      </button>
                      <button
                        type="button"
                        className={`chip ${fxConfig.filmGrain ? 'on' : ''}`}
                        onClick={() => setFxConfig({ ...fxConfig, filmGrain: !fxConfig.filmGrain })}
                      >
                        🎞 Grain
                      </button>
                      <button
                        type="button"
                        className={`chip warn ${fxConfig.glyphScramble ? 'on' : ''}`}
                        title="Cảnh báo: Bật sẽ xáo ký tự #/§/∆ khi gõ (mặc định TẮT ở V3 để chữ Việt sắc nét)"
                        onClick={() => setFxConfig({ ...fxConfig, glyphScramble: !fxConfig.glyphScramble })}
                      >
                        ⚡ Scramble
                      </button>
                    </div>
                    <div className="fx-sliders">
                      <label>
                        <span>Biên độ Lia Cam <b>{Math.round(fxConfig.cameraMotion * 100)}%</b></span>
                        <input
                          type="range" min={0} max={1} step={0.05} value={fxConfig.cameraMotion}
                          onChange={(e) => setFxConfig({ ...fxConfig, cameraMotion: Number(e.target.value) })}
                        />
                      </label>
                      <label>
                        <span>Nền Động <b>{Math.round(fxConfig.backdropIntensity * 100)}%</b></span>
                        <input
                          type="range" min={0} max={1} step={0.05} value={fxConfig.backdropIntensity}
                          onChange={(e) => setFxConfig({ ...fxConfig, backdropIntensity: Number(e.target.value) })}
                        />
                      </label>
                      <label>
                        <span>Hạt Sáng <b>{Math.round(fxConfig.particles * 100)}%</b></span>
                        <input
                          type="range" min={0} max={1} step={0.05} value={fxConfig.particles}
                          onChange={(e) => setFxConfig({ ...fxConfig, particles: Number(e.target.value) })}
                        />
                      </label>
                      <label>
                        <span>RGB/Glitch <b>{Math.round(fxConfig.glitchAmount * 100)}%</b></span>
                        <input
                          type="range" min={0} max={1} step={0.05} value={fxConfig.glitchAmount}
                          onChange={(e) => setFxConfig({ ...fxConfig, glitchAmount: Number(e.target.value), chromaGhost: Number(e.target.value) })}
                        />
                      </label>
                    </div>
                  </div>
                )}

                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8, alignItems: 'center' }}>
                  <input
                    type="text"
                    value={versionTag}
                    onChange={(e) => setVersionTag(e.target.value)}
                    placeholder="Nhãn phiên bản (vd: final, karaoke)"
                    style={{ flex: '1 1 160px', fontSize: 11, padding: '5px 8px', borderRadius: 6, background: '#05070e', color: '#eef2ff', border: '1px solid rgba(148,163,210,0.22)' }}
                  />
                  <input
                    type="text"
                    value={versionNote}
                    onChange={(e) => setVersionNote(e.target.value)}
                    placeholder="Ghi chú thay đổi (tùy chọn)"
                    style={{ flex: '2 1 200px', fontSize: 11, padding: '5px 8px', borderRadius: 6, background: '#05070e', color: '#eef2ff', border: '1px solid rgba(148,163,210,0.22)' }}
                  />
                </div>
                <div className="wb-actions">
                  <span className="wb-summary">
                    {fxConfig.cameraMode || 'congabuon-gimbal'} · {fxConfig.entranceMode || 'congabuon-flow'} · {fxConfig.lyricStageMode || 'pure-macro-code'}
                  </span>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button type="button" className="btn sm" onClick={() => void handleCopyConfig()}>
                      <Copy size={12} /> Copy Cấu Hình
                    </button>
                    <button
                      type="button"
                      className="btn sm primary"
                      onClick={() => void handleRender()}
                      disabled={activeJob?.status === 'running'}
                    >
                      <Film size={12} /> Áp dụng & Dựng Video MP4
                    </button>
                  </div>
                </div>
              </div>

              {versions.length > 0 && (
                <div style={{ marginTop: 8, padding: 10, borderRadius: 8, background: 'rgba(10,14,24,0.85)', border: '1px solid rgba(148,163,210,0.2)' }}>
                  <div style={{ fontSize: 11, fontWeight: 700, color: '#7dcfff', marginBottom: 6, fontFamily: 'var(--mono)' }}>
                    📂 Lịch sử phiên bản đã xuất ({versions.length}) · Active: {activeVersion || '—'}
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 160, overflowY: 'auto' }}>
                    {versions.map((v) => (
                      <div key={v.versionId} style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 6, padding: '6px 8px', borderRadius: 6, border: v.isActive ? '1px solid rgba(74,222,128,0.5)' : '1px solid rgba(148,163,210,0.16)', background: '#05070e' }}>
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div style={{ fontSize: 11, fontWeight: 600, fontFamily: 'var(--mono)', color: v.isActive ? '#4ade80' : '#eef2ff' }}>
                            {v.versionId}{v.tag ? ` · #${v.tag}` : ''}{v.isActive ? ' [ĐANG DÙNG]' : ''} · {v.sizeMB.toFixed(1)} MB
                          </div>
                          <div style={{ fontSize: 10, color: '#94a3b8', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {v.note || v.diffSummary} — {v.filename}
                          </div>
                        </div>
                        <div style={{ display: 'flex', gap: 4 }}>
                          <a href={v.videoUrl || `/api/projects/${project.projectId}/versions/${v.versionId}/video`} download={v.filename} className="btn sm cyan">
                            <Download size={11} /> Tải
                          </a>
                          {!v.isActive && (
                            <button type="button" className="btn sm" onClick={() => void handleActivateVersion(v.versionId)}>
                              ★ Bản chính
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {statusMsg && (
                <div style={{ fontSize: 11, color: '#4ade80', fontFamily: 'var(--mono)' }}>{statusMsg}</div>
              )}
            </>
          ) : (
            <div style={{ textAlign: 'center', color: '#64748b', maxWidth: 380 }}>
              <Code2 size={40} style={{ color: '#c099ff', marginBottom: 10 }} />
              <div style={{ fontSize: 15, fontWeight: 600, color: '#eef2ff', marginBottom: 6 }}>
                Select or Create a Lyrics Code Project
              </div>
              <div style={{ fontSize: 12, lineHeight: 1.6 }}>
                Paste a TikTok / YouTube / SoundCloud link or upload audio on the left to automatically isolate vocals, cross-check lyrics, sync every character to the beat, and preview in 3D Macro IDE style.
              </div>
            </div>
          )}
        </main>

        {/* Right Sidebar: Interactive Lyrics-Code Timeline Editor */}
        <aside className="panel right">
          <div className="panel-section" style={{ flex: 1 }}>
            <h3 className="section-title">
              <Code2 size={13} /> Code Timeline Editor ({project?.lines.length || 0} lines)
            </h3>
            {!project ? (
              <div style={{ fontSize: 11, color: '#64748b' }}>No project loaded.</div>
            ) : (
              project.lines.map((ln, idx) => {
                const ch = choreoMap.get(ln.lineIndex);
                return (
                  <div key={ln.lineIndex} className={`line-card ${idx === currentLineIdx ? 'active' : ''}`}>
                    <div className="line-head">
                      <button
                        className="btn sm"
                        style={{ padding: '1px 6px', fontSize: 10 }}
                        onClick={() => seekToLine(ln, idx)}
                      >
                        <Play size={9} /> {fmtMs(ln.startMs)} → {fmtMs(ln.endMs)}
                      </button>
                      <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                        {ch && ch.role === 'kime' && <span className="badge-kime">KIME ⚡</span>}
                        {ch && ch.role === 'branch' && <span className="badge-branch">BRANCH ⎇</span>}
                        {ch && ch.role === 'accent' && <span className="badge-accent">ARC ✦</span>}
                        <span
                          className={
                            ln.errorSquiggleRange
                              ? 'badge-err'
                              : ln.source === 'reference_verified' || ln.source === 'manual'
                                ? 'badge-verified'
                                : 'badge-asr'
                          }
                        >
                          {ln.source === 'reference_verified'
                            ? `VERIFIED ${ln.matchScore.toFixed(0)}%`
                            : ln.source === 'declaration'
                              ? 'AST'
                              : ln.source.toUpperCase()}
                        </span>
                      </div>
                    </div>
                    {ln.lyricSource && (
                      <div className="line-lyric" title={ln.lyricSource}>
                        ♪ {ln.lyricSource}
                      </div>
                    )}
                    <input
                      type="text"
                      className="mono"
                      value={ln.rawCode}
                      onChange={(e) => updateLine(idx, { rawCode: e.target.value })}
                      style={{ fontSize: 11, padding: '6px 8px' }}
                    />
                    <div className="line-actions">
                      <button className="btn sm" onClick={() => shiftLineTiming(idx, -50)}>-50ms</button>
                      <button className="btn sm" onClick={() => shiftLineTiming(idx, 50)}>+50ms</button>
                      <button
                        className={`btn sm ${ln.fxLock ? 'cyan' : ''}`}
                        title="Lock FX choreography for Omakase Shuffle"
                        onClick={() => updateLine(idx, { fxLock: !ln.fxLock })}
                      >
                        {ln.fxLock ? <Lock size={10} /> : <Unlock size={10} />}
                      </button>
                      <button
                        className={`btn sm ${ln.errorSquiggleRange ? 'badge-err' : ''}`}
                        onClick={() => toggleErrorSquiggle(idx)}
                        style={{ marginLeft: 'auto' }}
                      >
                        {ln.errorSquiggleRange ? 'Squiggle ON' : 'Squiggle'}
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>
      </div>
    </div>
  );
};
