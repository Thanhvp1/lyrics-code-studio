import type {
  BackdropMode,
  CameraRigId,
  FxConfig,
  FxEvent,
  FxMood,
  FxPlan,
  InterludeSpan,
  LineChoreography,
  LineRole,
  ProjectData,
} from '../types';

export const DEFAULT_FX_CONFIG: FxConfig = {
  mood: 'auto-dynamic',
  seed: 20261222,
  cameraMotion: 0.78,
  backdropIntensity: 0.30,
  chromaGhost: 0.0,
  glitchAmount: 0.0,
  particles: 0.25,
  hudMode: 'off',
  lyricPill: false,
  mascot: false,
  glyphScramble: false,
  koma: 0,
  filmGrain: false,
  typingSfx: false,
  cameraMode: 'congabuon-gimbal',
  entranceMode: 'congabuon-flow',
  lyricStageMode: 'pure-macro-code',
  showLineNumbers: true,
  showInterludeBar: true,
  showReflection: true,
  targetFps: 60,
};

export interface MoodPresetDef {
  cameraMotion: number;
  backdropIntensity: number;
  chromaGhost: number;
  glitchAmount: number;
  particles: number;
  hudMode: FxConfig['hudMode'];
  mascot: boolean;
  glyphScramble: boolean;
  koma: number;
  cameraPool: CameraRigId[];
  backdropPool: BackdropMode[];
  accentPool: string[];
}

export const MOOD_PRESETS: Record<FxMood, MoodPresetDef> = {
  'auto-dynamic': {
    cameraMotion: 0.78,
    backdropIntensity: 0.30,
    chromaGhost: 0.0,
    glitchAmount: 0.0,
    particles: 0.25,
    hudMode: 'off',
    mascot: false,
    glyphScramble: false,
    koma: 0,
    cameraPool: ['slant-right', 'slant-left', 'arc-sweep', 'beat-breath'],
    backdropPool: ['aurora', 'mesh', 'duotone', 'nebula-bokeh', 'grid-rings'],
    accentPool: ['#7dcfff', '#ff9ee3', '#c099ff', '#ffc777', '#ff4d6d'],
  },
  emotional: {
    cameraMotion: 0.65,
    backdropIntensity: 0.45,
    chromaGhost: 0.0,
    glitchAmount: 0.0,
    particles: 0.35,
    hudMode: 'safe-minimal',
    mascot: false,
    glyphScramble: false,
    koma: 0,
    cameraPool: ['slant-right', 'arc-sweep', 'beat-breath', 'slant-left'],
    backdropPool: ['aurora', 'mesh', 'nebula-bokeh', 'duotone'],
    accentPool: ['#ff9ee3', '#c099ff', '#7dcfff', '#ffd580'],
  },
  'glitch-cyber': {
    cameraMotion: 0.90,
    backdropIntensity: 0.75,
    chromaGhost: 0.35,
    glitchAmount: 0.35,
    particles: 0.70,
    hudMode: 'full-telemetry',
    mascot: false,
    glyphScramble: false,
    koma: 0,
    cameraPool: ['slant-left', 'slant-right', 'arc-sweep', 'windup-crash'],
    backdropPool: ['grid-rings', 'duotone', 'nebula-bokeh'],
    accentPool: ['#00f6ff', '#ff2e97', '#39ff14', '#ffe66d'],
  },
  'pop-kinetic': {
    cameraMotion: 0.85,
    backdropIntensity: 0.65,
    chromaGhost: 0.0,
    glitchAmount: 0.0,
    particles: 0.60,
    hudMode: 'safe-minimal',
    mascot: true,
    glyphScramble: false,
    koma: 0,
    cameraPool: ['slant-right', 'slant-left', 'arc-sweep', 'beat-breath'],
    backdropPool: ['duotone', 'mesh', 'aurora', 'nebula-bokeh'],
    accentPool: ['#ff7ec9', '#ffd580', '#86e1fc', '#c099ff'],
  },
  'hologram-scifi': {
    cameraMotion: 0.74,
    backdropIntensity: 0.78,
    chromaGhost: 0.0,
    glitchAmount: 0.0,
    particles: 0.55,
    hudMode: 'full-telemetry',
    mascot: false,
    glyphScramble: false,
    koma: 0,
    cameraPool: ['top-inspect', 'arc-sweep', 'slant-right', 'beat-breath'],
    backdropPool: ['grid-rings', 'duotone'],
    accentPool: ['#38f8ff', '#ff6b4a', '#7dcfff', '#86e1fc'],
  },
  'minimal-clean': {
    cameraMotion: 0.45,
    backdropIntensity: 0.0,
    chromaGhost: 0.0,
    glitchAmount: 0.0,
    particles: 0.0,
    hudMode: 'off',
    mascot: false,
    glyphScramble: false,
    koma: 0,
    cameraPool: ['slant-right'],
    backdropPool: ['mesh'],
    accentPool: ['#7dcfff'],
  },
};

const EMOTIONAL_COMPOUNDS = [
  'nguyệt quang', 'hình dung', 'trái tim', 'mộng mơ', 'thầm thương',
  'thắm thiết', 'cả đời', 'lẻ loi', 'thu đông', 'xuân hạ',
  'gió mưa', 'bủa vây', 'lặng im', 'đôi môi', 'chở che',
  'cồn cào', 'mệt nhoài', 'chia ly', 'chấm hết', 'phải buồn',
  'níu kéo', 'dứt khoát', 'nôn nao', 'chờ đợi', 'thay thế',
  'quên đi', 'không thể', 'tổn thương', 'cô đơn', 'vỡ tan',
];

const STOPWORDS = new Set([
  'và', 'là', 'của', 'cho', 'với', 'được', 'những', 'này', 'kia',
  'một', 'các', 'trong', 'khi', 'thì', 'mà', 'như', 'rằng', 'thể',
  'đi', 'ra', 'vào', 'lên', 'xuống', 'anh', 'em', 'ta', 'ai', 'ơi',
]);

export function hash01(seed: number, a: number, b = 0): number {
  let x = (Math.imul(seed | 0, 374761393) + Math.imul(a | 0, 668265263) + Math.imul(b | 0, 144665)) | 0;
  x = Math.imul(x ^ (x >>> 13), 1274126177) | 0;
  x = x ^ (x >>> 16);
  return (x >>> 0) / 4294967296;
}

export function extractFocusWord(lyric: string): string {
  const nfc = (lyric || '').normalize('NFC').trim();
  if (!nfc) return '';
  const low = nfc.toLowerCase();
  for (const comp of EMOTIONAL_COMPOUNDS) {
    if (low.includes(comp)) return comp.toUpperCase();
  }
  const words = nfc.replace(/[^\p{L}\p{N}\s]/gu, ' ').split(/\s+/).filter(Boolean);
  if (words.length === 0) return '';
  const meaningful = words.filter((w) => !STOPWORDS.has(w.toLowerCase()) && w.length >= 2);
  const chosen = meaningful.length >= 2 ? meaningful.slice(-2) : (meaningful.length ? meaningful : words.slice(-2));
  return chosen.join(' ').toUpperCase();
}

function normKey(s: string): string {
  return (s || '').normalize('NFC').trim().toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, '').replace(/\s+/g, ' ');
}

function meanEnv(env: number[] | undefined, fps: number, sMs: number, eMs: number): number {
  if (!env || env.length === 0) return 0.5;
  const f = Math.max(1, fps || 30);
  const i0 = Math.max(0, Math.min(env.length - 1, Math.round((sMs / 1000) * f)));
  const i1 = Math.max(i0 + 1, Math.min(env.length, Math.round((eMs / 1000) * f) + 1));
  let sum = 0;
  for (let i = i0; i < i1; i++) sum += env[i];
  return sum / Math.max(1, i1 - i0) / 100;
}

export function mergeFxConfig(base?: Partial<FxConfig>, override?: Partial<FxConfig>): FxConfig {
  const rawMood = override?.mood ?? base?.mood ?? DEFAULT_FX_CONFIG.mood;
  const mood: FxMood = rawMood in MOOD_PRESETS ? (rawMood as FxMood) : 'auto-dynamic';
  const preset = MOOD_PRESETS[mood];
  const cfg: FxConfig = {
    ...DEFAULT_FX_CONFIG,
    mood,
    cameraMotion: preset.cameraMotion,
    backdropIntensity: preset.backdropIntensity,
    chromaGhost: preset.chromaGhost,
    glitchAmount: preset.glitchAmount,
    particles: preset.particles,
    hudMode: preset.hudMode,
    mascot: preset.mascot,
    glyphScramble: preset.glyphScramble,
    koma: preset.koma,
  };
  if (base) {
    Object.assign(cfg, Object.fromEntries(Object.entries(base).filter(([, v]) => v !== undefined)));
    // Re-apply preset defaults only if override explicitly switched mood without specifying sliders
  }
  if (override) {
    const switchingMood = override.mood && override.mood !== base?.mood;
    if (switchingMood) {
      cfg.cameraMotion = preset.cameraMotion;
      cfg.backdropIntensity = preset.backdropIntensity;
      cfg.chromaGhost = preset.chromaGhost;
      cfg.glitchAmount = preset.glitchAmount;
      cfg.particles = preset.particles;
      cfg.hudMode = preset.hudMode;
      cfg.mascot = preset.mascot;
      cfg.glyphScramble = preset.glyphScramble;
      cfg.koma = preset.koma;
    }
    for (const [k, v] of Object.entries(override)) {
      if (v !== undefined) {
        (cfg as unknown as Record<string, unknown>)[k] = v;
      }
    }
  }
  cfg.mood = mood;
  return cfg;
}

export function resolveFxPlan(project: ProjectData, override?: Partial<FxConfig>): FxPlan {
  const baseCfg = project.fxPlan?.config || project.meta.fxConfig;
  const cfg = mergeFxConfig(baseCfg, override);
  const seedChanged = override?.seed !== undefined && override.seed !== baseCfg?.seed;
  const moodChanged = override?.mood !== undefined && override.mood !== baseCfg?.mood;

  // Fast path: reuse precomputed backend plan when seed & mood didn't change
  if (project.fxPlan && !seedChanged && !moodChanged) {
    return {
      ...project.fxPlan,
      config: cfg,
    };
  }

  const preset = MOOD_PRESETS[cfg.mood] || MOOD_PRESETS['auto-dynamic'];
  const lines = project.lines || [];
  const bass = project.beats?.bassEnvelope;
  const mid = project.beats?.midEnvelope;
  const envFps = project.beats?.fps || project.meta.fps || 30;
  const durationMs = project.meta.durationMs || 15000;
  const seed = cfg.seed | 0;

  const energies = lines.map((ln) => 0.65 * meanEnv(bass, envFps, ln.startMs, ln.endMs) + 0.35 * meanEnv(mid, envFps, ln.startMs, ln.endMs));
  const sortedE = [...energies].sort((a, b) => a - b);
  const highThresh = sortedE.length ? sortedE[Math.min(sortedE.length - 1, Math.floor(sortedE.length * 0.72))] : 0.6;

  const unify = new Map<string, { cam: CameraRigId; bg: BackdropMode; accent: string }>();
  const lineChoreo: LineChoreography[] = [];
  const events: FxEvent[] = [];
  const interludes: InterludeSpan[] = [];
  const decorOpts: LineChoreography['decorStyle'][] = ['brackets', 'rings', 'waveform', 'sparks'];

  let narrativeCount = 0;
  let currentBg: BackdropMode = preset.backdropPool[Math.floor(hash01(seed, 1, 7) * preset.backdropPool.length) % preset.backdropPool.length];
  let lastCam = '';

  for (let i = 0; i < lines.length; i++) {
    const ln = lines[i];
    let role: LineRole = 'narrative';
    if (ln.kind === 'declaration' || ln.kind === 'closer') {
      role = i > lines.length / 2 && ln.kind === 'closer' ? 'outro' : 'intro';
    } else if (ln.kind === 'error' || ln.errorSquiggleRange || (ln.lyricSource || '').trim().endsWith('!')) {
      role = 'kime';
    } else if (ln.kind === 'control') {
      role = 'branch';
    } else if (energies[i] >= Math.max(0.55, highThresh) && ln.kind !== 'statement_arg') {
      role = 'accent';
    }

    const nk = normKey(ln.lyricSource || '');
    const repeated = nk.length > 0 && unify.has(nk) && ln.kind !== 'declaration' && ln.kind !== 'closer';

    let cam: CameraRigId = 'slant-right';
    let bg: BackdropMode = 'mesh';
    let accent = '#7dcfff';

    if (cfg.mood === 'minimal-clean') {
      cam = 'slant-right';
      bg = 'mesh';
      accent = '#7dcfff';
    } else if (repeated) {
      const hit = unify.get(nk)!;
      cam = hit.cam;
      bg = hit.bg;
      accent = hit.accent;
    } else {
      if (role === 'branch' || role === 'kime' || narrativeCount % 3 === 0) {
        const idx = Math.floor(hash01(seed, ln.lineIndex, 19) * preset.backdropPool.length) % preset.backdropPool.length;
        let cand = preset.backdropPool[idx];
        if (cand === currentBg && preset.backdropPool.length > 1) {
          cand = preset.backdropPool[(idx + 1) % preset.backdropPool.length];
        }
        currentBg = cand;
      }
      bg = currentBg;

      if (role === 'kime') cam = 'windup-crash';
      else if (role === 'branch') cam = 'top-inspect';
      else if (role === 'intro' || role === 'outro') cam = 'beat-breath';
      else {
        const alt = preset.cameraPool.filter((c) => c !== 'windup-crash' && c !== 'top-inspect');
        const pool = alt.length ? alt : preset.cameraPool;
        const idx = (narrativeCount + Math.floor(hash01(seed, 3, 11) * pool.length)) % pool.length;
        cam = pool[idx];
        if (cam === lastCam && pool.length > 1) cam = pool[(idx + 1) % pool.length];
      }

      accent = role === 'kime' ? '#ff4d6d' : preset.accentPool[Math.floor(hash01(seed, ln.lineIndex, 41) * preset.accentPool.length) % preset.accentPool.length];
      if (nk && ln.kind !== 'declaration' && ln.kind !== 'closer') {
        unify.set(nk, { cam, bg, accent });
      }
    }
    if (role === 'narrative' || role === 'accent') narrativeCount++;
    lastCam = cam;

    lineChoreo.push({
      lineIndex: ln.lineIndex,
      role,
      cameraRig: cam,
      backdropMode: bg,
      accentColor: accent,
      focusWord: ln.kind === 'declaration' || ln.kind === 'closer' ? '' : extractFocusWord(ln.lyricSource || ''),
      decorStyle: cfg.mood === 'minimal-clean' ? 'none' : decorOpts[Math.floor(hash01(seed, ln.lineIndex, 61) * decorOpts.length) % decorOpts.length],
      energy: Number((energies[i] || 0.5).toFixed(3)),
    });

    if (cfg.mood !== 'minimal-clean') {
      if (role === 'kime') {
        events.push({ timeMs: ln.startMs, durationMs: Math.max(450, ln.endMs - ln.startMs), type: 'targetLock', amp: 1, lineIndex: ln.lineIndex });
        events.push({ timeMs: ln.startMs, durationMs: 460, type: 'chromaSpike', amp: Math.max(0.5, cfg.chromaGhost), lineIndex: ln.lineIndex });
        events.push({ timeMs: ln.startMs, durationMs: 220, type: 'bloomFlash', amp: 0.78, lineIndex: ln.lineIndex });
        events.push({ timeMs: Math.min(durationMs, ln.startMs + 60), durationMs: 300, type: 'anamorphicFlare', amp: 0.9, lineIndex: ln.lineIndex });
        if (cfg.glitchAmount >= 0.2) events.push({ timeMs: ln.startMs, durationMs: 145, type: 'sliceGlitch', amp: cfg.glitchAmount, lineIndex: ln.lineIndex });
      } else if (role === 'branch') {
        events.push({ timeMs: ln.startMs, durationMs: 280, type: 'chromaSpike', amp: cfg.chromaGhost * 0.5, lineIndex: ln.lineIndex });
        events.push({ timeMs: ln.startMs, durationMs: 200, type: 'anamorphicFlare', amp: 0.45, lineIndex: ln.lineIndex });
      } else if (role === 'accent' && cfg.chromaGhost >= 0.3) {
        events.push({ timeMs: ln.startMs, durationMs: 260, type: 'chromaSpike', amp: cfg.chromaGhost * 0.55, lineIndex: ln.lineIndex });
      }
      if (ln.kind !== 'closer' && ln.kind !== 'declaration' && ln.endMs < durationMs) {
        events.push({ timeMs: ln.endMs, durationMs: 620, type: 'impactRing', amp: role === 'kime' ? 1 : 0.72, lineIndex: ln.lineIndex });
      }
    }
  }

  // Detect empty instrumental gaps >= 1150ms across intro, between any lines, and outro
  if (lines.length > 0 && lines[0].startMs >= 1300) {
    interludes.push({
      startMs: 120,
      endMs: lines[0].startMs - 110,
      label: 'LOADING',
    });
  }
  for (let i = 1; i < lines.length; i++) {
    const prevEnd = lines[i - 1].endMs;
    const curStart = lines[i].startMs;
    if (curStart - prevEnd >= 1150) {
      interludes.push({
        startMs: prevEnd + 90,
        endMs: curStart - 90,
        label: 'LOADING',
      });
    }
  }
  if (lines.length > 0 && durationMs - lines[lines.length - 1].endMs >= 1500) {
    interludes.push({
      startMs: lines[lines.length - 1].endMs + 120,
      endMs: durationMs - 200,
      label: 'LOADING',
    });
  }

  if (cfg.mood !== 'minimal-clean') {
    for (const d of project.beats?.dropMs || []) {
      if (d >= 0 && d <= durationMs) {
        events.push({ timeMs: d, durationMs: 260, type: 'bloomFlash', amp: 0.95 });
        if (cfg.glitchAmount >= 0.15) events.push({ timeMs: d, durationMs: 170, type: 'sliceGlitch', amp: Math.min(1, cfg.glitchAmount * 1.15) });
        events.push({ timeMs: d, durationMs: 760, type: 'impactRing', amp: 1 });
      }
    }
  }
  events.sort((a, b) => a.timeMs - b.timeMs);

  return { config: cfg, lineChoreo, events, interludes };
}

export function getActiveEventAmp(events: FxEvent[], type: FxEvent['type'], timeMs: number): { active: boolean; progress: number; amp: number } {
  let bestAmp = 0;
  let bestProg = 0;
  let active = false;
  for (const ev of events) {
    if (ev.type !== type) continue;
    const dur = Math.max(40, ev.durationMs);
    if (timeMs >= ev.timeMs && timeMs <= ev.timeMs + dur) {
      const p = (timeMs - ev.timeMs) / dur;
      if (!active || ev.amp >= bestAmp) {
        active = true;
        bestAmp = ev.amp;
        bestProg = p;
      }
    }
  }
  return { active, progress: bestProg, amp: bestAmp };
}
