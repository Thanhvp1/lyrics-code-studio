/* ============================================================
   Lyrics Code Studio V4.1 — Clean Visual Editor & NVENC Bridge
   - Pure Visual Director UI (AI audio/lyrics prep runs via Antigravity Agent)
   - Removes inline AI Auto-Sync & URL AI Ingest widgets cleanly
   - Zero-allocation 60fps render cache (no Gimbal/React thrashing)
   - Instant compressed preview audio loader using server _studioMeta beats
   - Persistent Global Studio Activity HUD (Load / Save / Omakase / NVENC Export)
   ============================================================ */
(() => {
  'use strict';

  const ST = {
    projects: [],
    projectId: null,
    codeProject: null,
    codeRevision: 0,
    cachedRenderProject: null,
    cachedRenderKey: '',
    visualMode: 'jizura', // 'jizura' | 'code3d' | 'hybrid'
    lang: 'ts',
    preset: 'macro-3d-vscode',
    cameraMode: 'congabuon-gimbal',
    entranceMode: 'congabuon-flow',
    mood: 'auto-dynamic',
    overlayEl: null,
    lastOvW: '',
    lastOvH: '',
    hybridCanvas: null,
    hybridCtx: null,
    syncTimer: 0,
    previewAbort: null,
    activeJob: null,
    booted: false,
    loadingProject: false,
    loadSeq: 0,
    lastRenderUrl: null,
    decodeCtx: null,
    hudTimer: 0,
    hudAutoHide: 0,
    hudStartedAt: 0,
    versions: [],
    activeVersion: null,
    activeExportFilename: null,
    versionTag: '',
    versionNote: '',
    hasSourceVideo: false,
    sourceVideoUrl: null,
    bgVideo: false,
    videoFxPreset: 'neon-ktv',
    layoutZone: 'center-free-tb',
    beatZoom: 0.45,
    beatFlash: 0.35,
    scrimAmount: 0.40,
    overlayGlow: 0.75,
    audioPolish: 'live-karaoke',
    subjectFocusMode: false,
    danceFxPreset: 'idol-neon-focus',
    neonAura: 0.78,
    ghostTrail: 0.55,
    subjectSpotlight: 0.65,
    bgBokeh: 0.55,
    autoTrackCam: true,
    slowMoMode: 'off',
    textBehindSubject: true,
    danceCutMode: 'highlight',
    motionBlur: 0.55,
    cameraPunch: 0.68,
    danceTextMode: 'off',
    slowMoEmphasis: 0,
    slowMoLetterbox: false,
    waterRipple: 0,
    snowfall: 0,
    dreamyBloom: 0,
    bgVideoEl: null,
    bgFgCanvas: null,
    bgFgCtx: null,
  };

  const VERSION_TAG_PRESETS = ['draft', 'final', 'tiktok', 'karaoke'];
  const VIDEO_FX_PRESETS = [
    ['neon-ktv', 'Neon KTV Cứu Sáng'],
    ['cinematic-mv', 'Điện Ảnh Teal & Orange'],
    ['dreamy-glow', 'Mộng Mơ Halation'],
    ['cyber-club', 'Cyberpunk RGB Club'],
    ['natural-clean', 'Màu Gốc Tự Nhiên'],
  ];
  const DANCE_FX_PRESETS = [
    ['capcut-dreamy-slowmo', 'CapCut Dreamy Slow-Mo (Thơ mộng · Gợn sóng · Tuyết rơi)'],
    ['kinetic-motion-pro', 'Kinetic Motion Pro (Chuyển động sạch — Không nhiễu)'],
    ['idol-neon-focus', 'Idol Neon Focus (Tách nền + Aura)'],
    ['cyber-saber-club', 'Cyber Saber Club (Dual Rim)'],
    ['dreamy-spotlight-slowmo', 'Dreamy Spotlight (Vàng ấm)'],
    ['clean-focus-pro', 'Clean Focus Pro (Tự nhiên)'],
  ];
  const DANCE_TEXT_MODES = [
    ['off', 'Tắt chữ (100% Vũ đạo sạch)'],
    ['karaoke-bottom', 'Karaoke MV Sạch (Dưới khung — Rõ chữ, 0 che người)'],
    ['minimal', 'Lời tối giản sau lưng'],
    ['behind', 'JIZURA Kinetic sau lưng'],
  ];
  const SLOWMO_MODES = [
    ['optical-flow-60fps', 'Bullet-Time 60fps (0.31x Focus Pull)'],
    ['off', 'Tốc độ gốc (Không Slow-Mo)'],
  ];
  const DANCE_CUT_MODES = [
    ['highlight', 'Cắt Highlight (Loại đoạn bị che)'],
    ['full', 'Giữ nguyên độ dài gốc'],
  ];
  const LAYOUT_ZONES = [
    ['center-free-tb', 'Né mặt giữa (Trên/Dưới)'],
    ['center-free-lr', 'Né giữa (Trái/Phải)'],
    ['top-safe', 'Vùng Trên (Né nhân vật phía dưới)'],
    ['full-stage', 'Toàn khung hình'],
  ];
  const AUDIO_POLISH_OPTS = [
    ['live-karaoke', 'Live Karaoke (-14 LUFS)'],
    ['studio-loudness', 'Chuẩn hóa Âm lượng'],
    ['off', 'Giữ nguyên Audio gốc'],
  ];
  const PREVIEW_CSS_FILTERS = {
    'neon-ktv': 'brightness(1.14) contrast(1.08) saturate(1.22)',
    'cinematic-mv': 'brightness(1.04) contrast(1.14) saturate(1.08)',
    'dreamy-glow': 'brightness(1.10) contrast(1.02) saturate(1.10)',
    'cyber-club': 'brightness(1.05) contrast(1.18) saturate(1.30)',
    'natural-clean': 'brightness(1.02) contrast(1.03) saturate(1.03)',
  };

  const PRESETS = [
    ['macro-3d-vscode', 'Macro 3D VS Code'],
    ['cyberpunk-terminal', 'Cyberpunk Terminal'],
    ['macos-split-console', 'macOS Split Console'],
    ['hologram-hud', 'Hologram HUD'],
    ['jizura-kinetic-hybrid', 'JIZURA Kinetic Hybrid'],
    ['neon-water-remix', 'Neon Water Remix (Mặt Nước TikTok)'],
  ];
  const CAMERAS = [
    ['congabuon-gimbal', 'Gimbal @congabuon'],
    ['jizura-arc-crane', 'JIZURA Arc Crane'],
    ['jizura-windup-dolly', 'Windup Dolly'],
    ['editorial-steady', 'Editorial Steady'],
    ['dynamic-choreo', 'Dynamic Choreo'],
  ];
  const ENTRANCES = [
    ['congabuon-flow', 'Smooth Flow'],
    ['jizura-caret-compose', 'Caret Compose'],
    ['jizura-rise-mask', 'Rise Mask'],
    ['jizura-elastic-pop', 'Elastic Pop'],
    ['jizura-word-slam', 'Word Slam'],
    ['jizura-rule-slide', 'Rule Slide'],
  ];
  const MOODS = [
    ['auto-dynamic', 'Auto Dynamic'],
    ['emotional', 'Emotional'],
    ['glitch-cyber', 'Glitch Cyber'],
    ['pop-kinetic', 'Pop Kinetic'],
    ['hologram-scifi', 'Hologram Sci-Fi'],
    ['minimal-clean', 'Minimal Clean'],
  ];

  function $(id) {
    return document.getElementById(id);
  }

  function getJ() {
    return window.J;
  }

  function toast(msg) {
    try {
      if (window.J && window.J.uiApi && window.J.uiApi.toast) {
        window.J.uiApi.toast(msg);
      }
    } catch {
      // ignore
    }
  }

  function fmtElapsed(ms) {
    const totalSec = Math.max(0, Math.floor(ms / 1000));
    const m = Math.floor(totalSec / 60);
    const s = totalSec % 60;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  /* ---------------- Global Studio Activity & Progress HUD ---------------- */
  function setHudVisible(on) {
    const hud = $('lcsGlobalHud');
    if (!hud) return;
    hud.hidden = !on;
  }

  function stopHudClock() {
    if (ST.hudTimer) {
      clearInterval(ST.hudTimer);
      ST.hudTimer = 0;
    }
  }

  function hudStart(tag, message, pct = 4, cancellable = false) {
    clearTimeout(ST.hudAutoHide);
    stopHudClock();
    const hud = $('lcsGlobalHud');
    if (!hud) return;
    ST.hudStartedAt = performance.now();
    hud.dataset.state = 'running';
    hud.hidden = false;
    const tagEl = $('lcsHudTag');
    const msgEl = $('lcsHudMsg');
    const pctEl = $('lcsHudPct');
    const elapEl = $('lcsHudElapsed');
    const fillEl = $('lcsHudFill');
    const cancelBtn = $('lcsHudCancel');
    const dlEl = $('lcsHudDl');
    if (tagEl) tagEl.textContent = tag;
    if (msgEl) msgEl.textContent = message;
    const clamped = Math.max(2, Math.min(99, Math.round(pct || 4)));
    if (pctEl) pctEl.textContent = `${clamped}%`;
    if (fillEl) fillEl.style.width = `${clamped}%`;
    if (elapEl) elapEl.textContent = '00:00';
    if (cancelBtn) cancelBtn.hidden = !cancellable;
    if (dlEl) dlEl.hidden = true;
    ST.hudTimer = setInterval(() => {
      const el = $('lcsHudElapsed');
      if (el) el.textContent = fmtElapsed(performance.now() - ST.hudStartedAt);
    }, 500);
  }

  function hudUpdate(pct, message, cancellable) {
    const hud = $('lcsGlobalHud');
    if (!hud || hud.hidden) return;
    if (message) {
      const msgEl = $('lcsHudMsg');
      if (msgEl) msgEl.textContent = message;
    }
    if (pct != null && Number.isFinite(Number(pct))) {
      const clamped = Math.max(1, Math.min(99, Math.round(Number(pct))));
      const pctEl = $('lcsHudPct');
      const fillEl = $('lcsHudFill');
      if (pctEl) pctEl.textContent = `${clamped}%`;
      if (fillEl) fillEl.style.width = `${clamped}%`;
    }
    if (typeof cancellable === 'boolean') {
      const cancelBtn = $('lcsHudCancel');
      if (cancelBtn) cancelBtn.hidden = !cancellable;
    }
    const elapEl = $('lcsHudElapsed');
    if (elapEl && ST.hudStartedAt > 0) {
      elapEl.textContent = fmtElapsed(performance.now() - ST.hudStartedAt);
    }
  }

  function hudFinish(state, tag, message, autoHideMs = 5000, dlUrl = null) {
    stopHudClock();
    clearTimeout(ST.hudAutoHide);
    const hud = $('lcsGlobalHud');
    if (!hud) return;
    hud.hidden = false;
    hud.dataset.state = state; // 'done' | 'error' | 'cancelled'
    const tagEl = $('lcsHudTag');
    const msgEl = $('lcsHudMsg');
    const pctEl = $('lcsHudPct');
    const fillEl = $('lcsHudFill');
    const cancelBtn = $('lcsHudCancel');
    const dlEl = $('lcsHudDl');
    const elapEl = $('lcsHudElapsed');
    if (tag && tagEl) tagEl.textContent = tag;
    if (msgEl) msgEl.textContent = message;
    if (pctEl) pctEl.textContent = state === 'done' ? '100%' : (state === 'cancelled' ? 'ĐÃ HỦY' : 'LỖI');
    if (fillEl) fillEl.style.width = '100%';
    if (cancelBtn) cancelBtn.hidden = true;
    if (elapEl && ST.hudStartedAt > 0) {
      elapEl.textContent = fmtElapsed(performance.now() - ST.hudStartedAt);
    }
    if (dlEl) {
      if (dlUrl) {
        dlEl.href = dlUrl;
        dlEl.hidden = false;
      } else {
        dlEl.hidden = true;
      }
    }
    if (autoHideMs > 0) {
      ST.hudAutoHide = setTimeout(() => {
        if (hud.dataset.state !== 'running') {
          hud.hidden = true;
        }
      }, autoHideMs);
    }
  }

  async function cancelActiveServerJob() {
    const jid = ST.activeJob;
    if (!jid) return;
    const cancelBtn = $('lcsHudCancel');
    if (cancelBtn) cancelBtn.disabled = true;
    hudUpdate(null, 'Đang gửi yêu cầu hủy xuất MP4 lên server…');
    try {
      await fetch(`/api/jobs/${encodeURIComponent(jid)}/cancel`, { method: 'POST' });
    } catch {
      // ignore network error
    } finally {
      if (cancelBtn) cancelBtn.disabled = false;
    }
  }

  /* ---------------- Remove Legacy Inline AI Buttons Cleanly ---------------- */
  function stripLegacyAiControls() {
    const btnAi = $('btnAiSync');
    if (btnAi) {
      btnAi.classList.add('lcs-ai-hidden');
      btnAi.remove();
    }
    const chkOnline = $('aiCheckOnline');
    if (chkOnline) {
      const row = chkOnline.closest('.row');
      if (row) {
        row.classList.add('lcs-ai-hidden');
        row.remove();
      } else {
        chkOnline.remove();
      }
    }
    const J = getJ();
    if (J && J.uiApi) {
      J.uiApi.aiSyncNow = async () => false;
    }
  }

  /* ---------------- Memoized Render Project (Zero 60fps Allocation) ---------------- */
  function bumpCodeProject(nextProj) {
    ST.codeProject = nextProj;
    ST.codeRevision += 1;
    ST.cachedRenderKey = '';
  }

  function aspectDims(aspect, res) {
    const base = Number(res) || 1080;
    const even = (n) => Math.max(64, Math.round(n / 2) * 2);
    switch (aspect) {
      case '16:9': return [even(base * 16 / 9), even(base)];
      case '9:16': return [even(base), even(base * 16 / 9)];
      case '4:3': return [even(base * 4 / 3), even(base)];
      case '3:4': return [even(base), even(base * 4 / 3)];
      case '1:1': return [even(base), even(base)];
      case '4:5': return [even(base), even(base * 5 / 4)];
      case '21:9': return [even(base * 21 / 9), even(base)];
      default: return [1080, 1920];
    }
  }

  function cloneCodeWithOverrides(base) {
    if (!base) return null;
    const P = (getJ() && getJ().ui && getJ().ui.project) || {};
    const aspect = P.aspect || (base.meta && base.meta.aspect) || '9:16';
    const [w, h] = aspectDims(aspect, 1080);
    const fps = Number(P.fps || (base.meta && base.meta.fps) || 60);
    const prevFx = (base.meta && base.meta.fxConfig) || {};
    const nextFx = Object.assign({}, prevFx, {
      mood: ST.mood,
      cameraMode: ST.cameraMode,
      entranceMode: ST.entranceMode,
      targetFps: fps,
      visualMode: ST.visualMode,
    });
    const nextMeta = Object.assign({}, base.meta || {}, {
      title: P.title || (base.meta && base.meta.title) || 'Untitled',
      artist: P.artist || (base.meta && base.meta.artist) || '',
      language: ST.lang,
      preset: ST.preset,
      aspect,
      width: w,
      height: h,
      fps,
      fxConfig: nextFx,
    });
    const nextFxPlan = base.fxPlan
      ? Object.assign({}, base.fxPlan, { config: nextFx })
      : undefined;
    return Object.assign({}, base, { meta: nextMeta, fxPlan: nextFxPlan });
  }

  function buildFallbackCodeProject() {
    const J = getJ();
    if (!J || !J.ui || !J.ui.plan) return null;
    const plan = J.ui.plan;
    const P = J.ui.project || {};
    const aspect = P.aspect || '9:16';
    const [w, h] = aspectDims(aspect, 1080);
    const fps = Number(P.fps || 60);
    const durMs = Math.max(4000, Math.round((plan.duration || 12) * 1000));
    const lines = [];
    (plan.lines || []).forEach((ln, idx) => {
      if (ln.interlude || !ln.text) return;
      const raw = `log("${String(ln.text).replace(/"/g, '\\"')}");`;
      const sMs = Math.max(0, Math.round((ln.start || 0) * 1000));
      const eMs = Math.max(sMs + 250, Math.round((ln.end || (ln.start + 1.5)) * 1000));
      const ts = [];
      for (let i = 0; i < raw.length; i++) {
        ts.push(Math.round(sMs + (i / Math.max(1, raw.length)) * (eMs - sMs)));
      }
      lines.push({
        lineIndex: idx,
        kind: 'statement',
        indent: 1,
        lyricSource: ln.text,
        rawCode: raw,
        tokens: [
          { text: 'log', type: 'function' },
          { text: '(', type: 'bracketCyan' },
          { text: `"${ln.text}"`, type: 'string' },
          { text: ')', type: 'bracketCyan' },
          { text: ';', type: 'plain' },
        ],
        errorSquiggleRange: null,
        charTimestampsMs: ts,
        startMs: sMs,
        endMs: eMs,
        vocalStartMs: sMs,
        vocalEndMs: eMs,
        source: 'jizura_local',
        matchScore: 100,
      });
    });
    return {
      projectId: ST.projectId || 'preview',
      meta: {
        title: P.title || 'Untitled',
        artist: P.artist || '',
        fileName: 'lyrics.ts',
        functionName: 'lyrics',
        language: ST.lang,
        preset: ST.preset,
        aspect,
        width: w,
        height: h,
        fps,
        durationMs: durMs,
        bpm: Number((P.timing && P.timing.bpm) || (J.ui.audio && J.ui.audio.bpm) || 120),
        audioFile: 'master_audio.wav',
        verificationConfidence: 100,
        verifiedLineCount: lines.length,
        totalLineCount: lines.length,
        droppedHallucinations: 0,
        fxConfig: {
          mood: ST.mood,
          seed: Number(P.seed || 123456789),
          cameraMotion: 0.72,
          backdropIntensity: 0.65,
          chromaGhost: 0.35,
          glitchAmount: 0.15,
          particles: 0.45,
          hudMode: 'safe-minimal',
          lyricPill: false,
          mascot: false,
          glyphScramble: false,
          koma: 1,
          filmGrain: false,
          typingSfx: false,
          cameraMode: ST.cameraMode,
          entranceMode: ST.entranceMode,
          lyricStageMode: 'pure-macro-code',
          showLineNumbers: true,
          showInterludeBar: true,
          showReflection: true,
          targetFps: fps,
          visualMode: ST.visualMode,
        },
      },
      beats: {
        bpm: Number((P.timing && P.timing.bpm) || 120),
        beatsMs: [],
        dropMs: [],
        fps: 30,
        bassEnvelope: [],
        midEnvelope: [],
        highEnvelope: [],
      },
      lines,
    };
  }

  function ensureLiveCodeProject() {
    if (!ST.codeProject) {
      bumpCodeProject(buildFallbackCodeProject());
    }
    return ST.codeProject;
  }

  function getCachedRenderProject() {
    const base = ensureLiveCodeProject();
    if (!base) return null;
    const J = getJ();
    const P = (J && J.ui && J.ui.project) || {};
    const key = [
      ST.codeRevision,
      ST.visualMode,
      ST.lang,
      ST.preset,
      ST.cameraMode,
      ST.entranceMode,
      ST.mood,
      P.aspect || '',
      P.fps || '',
      P.title || '',
      P.artist || '',
    ].join('|');
    if (key !== ST.cachedRenderKey || !ST.cachedRenderProject) {
      ST.cachedRenderProject = cloneCodeWithOverrides(base);
      ST.cachedRenderKey = key;
    }
    return ST.cachedRenderProject;
  }

  function syncOverlayBox(force = false) {
    const view = $('view');
    const ov = ST.overlayEl;
    if (!view || !ov) return;
    let nextW = '';
    let nextH = '';
    if (view.style.width && view.style.height) {
      nextW = view.style.width;
      nextH = view.style.height;
    } else {
      const r = view.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) {
        nextW = `${r.width}px`;
        nextH = `${r.height}px`;
      }
    }
    if (nextW && nextH && (force || nextW !== ST.lastOvW || nextH !== ST.lastOvH)) {
      ov.style.width = nextW;
      ov.style.height = nextH;
      ST.lastOvW = nextW;
      ST.lastOvH = nextH;
    }
  }

  function setVisualMode(mode) {
    if (!['jizura', 'code3d', 'hybrid'].includes(mode)) return;
    ST.visualMode = mode;
    ST.cachedRenderKey = '';
    document.querySelectorAll('.lcs-mode-btn').forEach((b) => {
      b.classList.toggle('is-active', b.getAttribute('data-vmode') === mode);
    });
    const codePanel = $('lcsCodePanel');
    if (codePanel) codePanel.hidden = mode === 'jizura';
    const ov = ST.overlayEl;
    if (ov) {
      ov.hidden = mode === 'jizura';
      syncOverlayBox(true);
    }
    try {
      sessionStorage.setItem('lcs.visualMode', mode);
    } catch {
      // ignore
    }
    const J = getJ();
    if (J && J.ui) {
      if (J.ui.project) {
        J.ui.project._studioMeta = Object.assign({}, J.ui.project._studioMeta || {}, { visualMode: mode });
      }
      if (mode !== 'jizura' && !ST.codeProject) {
        scheduleTranspileSync(60);
      }
      J.ui.need = true;
    }
  }

  function scheduleTranspileSync(delayMs = 420) {
    if (ST.loadingProject) return;
    clearTimeout(ST.syncTimer);
    ST.syncTimer = setTimeout(() => {
      void runTranspilePreview();
    }, delayMs);
  }

  async function runTranspilePreview() {
    const J = getJ();
    if (!J || !J.ui || !J.ui.project || ST.loadingProject) return;
    if (ST.previewAbort) {
      try { ST.previewAbort.abort(); } catch { /* ignore */ }
    }
    const ac = new AbortController();
    ST.previewAbort = ac;

    const jp = Object.assign({}, J.ui.project, {
      _studioMeta: Object.assign({}, J.ui.project._studioMeta || {}, {
        visualMode: ST.visualMode,
        durationSec: (J.ui.plan && J.ui.plan.duration) || undefined,
      }),
    });
    const reqBody = {
      jizuraProject: jp,
      projectId: ST.projectId || undefined,
      existingProject: ST.projectId ? undefined : (ST.codeProject || undefined),
      lang: ST.lang,
      preset: ST.preset,
    };
    try {
      const res = await fetch('/api/transpile-preview', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(reqBody),
        signal: ac.signal,
      });
      if (!res.ok || ac.signal.aborted) return;
      const data = await res.json();
      if (data && data.ok && data.project && !ac.signal.aborted) {
        bumpCodeProject(data.project);
        J.ui.need = true;
      }
    } catch {
      // keep existing preview
    } finally {
      if (ST.previewAbort === ac) ST.previewAbort = null;
    }
  }

  async function refreshProjectList(showFeedback = false) {
    const sel = $('lcsProjectSelect');
    if (!sel) return [];
    const btnRef = $('lcsRefreshProjBtn');
    if (btnRef) btnRef.disabled = true;
    try {
      const res = await fetch('/api/projects');
      if (!res.ok) return [];
      const list = await res.json();
      ST.projects = Array.isArray(list) ? list : [];
      const curVal = ST.projectId || '';
      sel.innerHTML = '<option value="">— Dự án mới (Local) —</option>' +
        ST.projects.map((p) => {
          let tag = '';
          if (p.hasVideo) {
            if (p.activeVersion) {
              const cnt = Number(p.versionCount || 1);
              tag = cnt > 1 ? ` [MP4 · ${p.activeVersion} · ${cnt}b]` : ` [MP4 · ${p.activeVersion}]`;
            } else {
              tag = ' [MP4]';
            }
          }
          const linesTag = p.lineCount ? ` · ${p.lineCount}d` : '';
          const title = String(p.title || p.projectId).replace(/[<>&"]/g, '');
          return `<option value="${p.projectId}">${title}${linesTag}${tag}</option>`;
        }).join('');
      if (curVal && ST.projects.some((p) => p.projectId === curVal)) {
        sel.value = curVal;
      } else {
        sel.value = '';
      }
      if (showFeedback) {
        if (ST.projectId && ST.projects.some((p) => p.projectId === ST.projectId)) {
          await loadServerProject(ST.projectId, false);
        } else {
          toast(`Đã làm mới danh sách (${ST.projects.length} dự án trên Server)`);
        }
      }
      return ST.projects;
    } catch {
      return [];
    } finally {
      if (btnRef) btnRef.disabled = false;
    }
  }

  /* ---------------- Fast Compressed Audio Loader (Skips Main-Thread Beat DP!) ---------------- */
  async function fetchBlobWithProgress(url, onPct) {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const total = Number(res.headers.get('content-length') || 0);
    const mime = res.headers.get('content-type') || 'audio/mpeg';
    if (!res.body || !res.body.getReader || total <= 0) {
      const blob = await res.blob();
      if (onPct) onPct(1, blob.size, blob.size);
      return blob;
    }
    const reader = res.body.getReader();
    const chunks = [];
    let loaded = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      loaded += value.byteLength;
      if (onPct) onPct(Math.min(1, loaded / total), loaded, total);
    }
    return new Blob(chunks, { type: mime });
  }

  function computePeaksFast(audioBuffer, bins = 1600) {
    const len = audioBuffer.length;
    const ch = audioBuffer.numberOfChannels;
    const ch0 = audioBuffer.getChannelData(0);
    const ch1 = ch > 1 ? audioBuffer.getChannelData(1) : null;
    const peaks = new Float32Array(bins);
    const per = Math.max(1, Math.floor(len / bins));
    const stride = Math.max(4, Math.floor(per / 64));
    for (let b = 0; b < bins; b++) {
      let m = 0;
      const e = Math.min(len, (b + 1) * per);
      for (let i = b * per; i < e; i += stride) {
        const v = ch1 ? Math.abs(0.5 * (ch0[i] + ch1[i])) : Math.abs(ch0[i]);
        if (v > m) m = v;
      }
      peaks[b] = m;
    }
    return peaks;
  }

  async function loadServerAudioFast(projectId, audioUrl, studioMeta, seqToken) {
    const J = getJ();
    if (!J || !J.ui || !audioUrl) return false;
    const audioNameEl = $('audioName');
    if (audioNameEl) audioNameEl.textContent = 'Đang tải âm thanh xem trước…';

    const blob = await fetchBlobWithProgress(audioUrl, (frac, loaded, total) => {
      if (seqToken !== ST.loadSeq) return;
      const mbLoaded = (loaded / 1048576).toFixed(1);
      const mbTotal = (total / 1048576).toFixed(1);
      hudUpdate(30 + frac * 45, `Đang tải âm thanh xem trước (${mbLoaded} / ${mbTotal} MB)…`);
    });
    if (seqToken !== ST.loadSeq) return false;

    const mime = blob.type || 'audio/mpeg';
    const ext = mime.includes('wav') ? 'wav' : (mime.includes('mp4') ? 'm4a' : (mime.includes('ogg') ? 'ogg' : 'mp3'));
    const file = new File([blob], `${projectId}.${ext}`, { type: mime });

    const preBeats = studioMeta && Array.isArray(studioMeta.beatsSec) && studioMeta.beatsSec.length > 4
      ? studioMeta.beatsSec
      : null;

    if (!preBeats) {
      hudUpdate(80, 'Đang phân tích nhịp & giải mã âm thanh…');
      await J.uiApi.loadAudioFile(file, true);
      return true;
    }

    hudUpdate(80, 'Đang giải mã sóng âm WebAudio…');
    const arrBuf = await blob.arrayBuffer();
    if (seqToken !== ST.loadSeq) return false;

    const AC = window.AudioContext || window.webkitAudioContext;
    if (!ST.decodeCtx || ST.decodeCtx.state === 'closed') {
      ST.decodeCtx = new AC();
    }
    const audioBuffer = await ST.decodeCtx.decodeAudioData(arrBuf.slice(0));
    if (seqToken !== ST.loadSeq) return false;

    hudUpdate(92, 'Đang dựng biểu đồ sóng & lưới nhịp Timeline…');
    const peaks = computePeaksFast(audioBuffer, 1600);
    const bpm = Number(studioMeta.bpm) || 120;
    const rawEnergy = Array.isArray(studioMeta.energy) ? studioMeta.energy : [];
    const energy = rawEnergy.length > 0 ? Float32Array.from(rawEnergy) : new Float32Array(1);
    const energyRate = Number(studioMeta.energyRate) || 30;

    J.uiApi.pause();
    J.ui.audio = {
      name: file.name,
      duration: audioBuffer.duration,
      sampleRate: audioBuffer.sampleRate,
      buffer: audioBuffer,
      bpm,
      beats: preBeats,
      energy,
      energyRate,
      peaks,
    };
    J.ui.audioFile = file;
    if (J.ui.project) {
      J.ui.project.audioName = file.name;
      if (J.ui.project.timing) J.ui.project.timing.snap = true;
    }
    if (audioNameEl) {
      const fmtT = J.fmtTime ? J.fmtTime(audioBuffer.duration) : `${Math.round(audioBuffer.duration)}s`;
      audioNameEl.textContent = `${file.name} (${fmtT} · ${bpm} BPM · Sẵn sàng)`;
    }
    J.uiApi.syncUI();
    J.uiApi.replan();
    return true;
  }

  function ensureBgVideoEl() {
    if (ST.bgVideoEl) return ST.bgVideoEl;
    const v = document.createElement('video');
    v.id = 'lcsBgVideoEl';
    v.muted = true;
    v.playsInline = true;
    v.preload = 'auto';
    v.crossOrigin = 'anonymous';
    v.style.display = 'none';
    v.addEventListener('loadeddata', () => {
      const J = getJ();
      if (J && J.ui) J.ui.need = true;
    });
    v.addEventListener('seeked', () => {
      const J = getJ();
      if (J && J.ui) J.ui.need = true;
    });
    document.body.appendChild(v);
    ST.bgVideoEl = v;
    return v;
  }

  function loadBgVideoSource(url) {
    ST.sourceVideoUrl = url || null;
    if (!url) {
      if (ST.bgVideoEl) {
        try {
          ST.bgVideoEl.pause();
          ST.bgVideoEl.removeAttribute('src');
          ST.bgVideoEl.load();
        } catch {
          // ignore
        }
      }
      return;
    }
    const v = ensureBgVideoEl();
    if (v.getAttribute('data-src') !== url) {
      v.setAttribute('data-src', url);
      v.src = url;
      v.load();
    }
  }

  function applyLayoutZoneToJizura(zone, shouldReplan = false) {
    const J = getJ();
    if (!J || !J.ui || !J.ui.project) return;
    if ((ST.bgVideo || ST.subjectFocusMode) && ST.hasSourceVideo) {
      J.ui.project.keyBg = 'off';
      const OPAQUE_PLATE_LAYOUTS = ['subtitleBar', 'splitScreen', 'shoji', 'shadowPlay', 'wall', 'panels'];
      J.ui.project.enabled = Object.assign({}, J.ui.project.enabled || {});
      J.ui.project.enabled.layout = Object.assign({}, J.ui.project.enabled.layout || {});
      for (const k of OPAQUE_PLATE_LAYOUTS) J.ui.project.enabled.layout[k] = false;
      if (zone === 'center-free-tb') {
        J.ui.project.centerFree = true;
        J.ui.project.centerDir = 'tb';
      } else if (zone === 'center-free-lr') {
        J.ui.project.centerFree = true;
        J.ui.project.centerDir = 'lr';
      } else {
        J.ui.project.centerFree = false;
      }
      if (shouldReplan && J.uiApi && J.uiApi.replan) {
        J.uiApi.replan();
      }
    }
  }

  function syncVideoFxUI() {
    const panel = $('lcsVideoFxPanel');
    if (panel) panel.hidden = !ST.hasSourceVideo;
    const chk = $('lcsBgVideoChk');
    if (chk) chk.checked = Boolean(ST.bgVideo);
    const pSel = $('lcsVideoFxPresetSel');
    if (pSel) pSel.value = ST.videoFxPreset;
    const zSel = $('lcsLayoutZoneSel');
    if (zSel) zSel.value = ST.layoutZone;
    const aSel = $('lcsAudioPolishSel');
    if (aSel) aSel.value = ST.audioPolish;
    const pairs = [
      ['lcsBeatZoomRange', 'lcsBeatZoomVal', ST.beatZoom],
      ['lcsBeatFlashRange', 'lcsBeatFlashVal', ST.beatFlash],
      ['lcsOverlayGlowRange', 'lcsOverlayGlowVal', ST.overlayGlow],
      ['lcsScrimRange', 'lcsScrimVal', ST.scrimAmount],
      ['lcsNeonAuraRange', 'lcsNeonAuraVal', ST.neonAura],
      ['lcsGhostTrailRange', 'lcsGhostTrailVal', ST.ghostTrail],
      ['lcsSpotlightRange', 'lcsSpotlightVal', ST.subjectSpotlight],
      ['lcsBgBokehRange', 'lcsBgBokehVal', ST.bgBokeh],
      ['lcsMotionBlurRange', 'lcsMotionBlurVal', ST.motionBlur],
      ['lcsCameraPunchRange', 'lcsCameraPunchVal', ST.cameraPunch],
      ['lcsSlowMoEmphasisRange', 'lcsSlowMoEmphasisVal', ST.slowMoEmphasis],
      ['lcsWaterRippleRange', 'lcsWaterRippleVal', ST.waterRipple],
      ['lcsSnowfallRange', 'lcsSnowfallVal', ST.snowfall],
      ['lcsDreamyBloomRange', 'lcsDreamyBloomVal', ST.dreamyBloom],
    ];
    pairs.forEach(([rId, vId, val]) => {
      const pct = Math.round(Math.max(0, Math.min(1, Number(val || 0))) * 100);
      const rEl = $(rId);
      const vEl = $(vId);
      if (rEl) rEl.value = String(pct);
      if (vEl) vEl.textContent = `${pct}%`;
    });
    const sfChk = $('lcsSubjectFocusChk');
    if (sfChk) sfChk.checked = Boolean(ST.subjectFocusMode);
    const sfOpts = $('lcsDanceOpts');
    if (sfOpts) sfOpts.hidden = !ST.subjectFocusMode;
    const dfSel = $('lcsDancePresetSel');
    if (dfSel) dfSel.value = ST.danceFxPreset;
    const smSel = $('lcsSlowMoSel');
    if (smSel) smSel.value = ST.slowMoMode;
    const dcSel = $('lcsDanceCutSel');
    if (dcSel) dcSel.value = ST.danceCutMode;
    const dtSel = $('lcsDanceTextSel');
    if (dtSel) dtSel.value = ST.danceTextMode;
    const tbChk = $('lcsTextBehindChk');
    if (tbChk) tbChk.checked = Boolean(ST.textBehindSubject);
    const atChk = $('lcsAutoTrackChk');
    if (atChk) atChk.checked = Boolean(ST.autoTrackCam);
    const lbChk = $('lcsSlowMoLetterboxChk');
    if (lbChk) lbChk.checked = Boolean(ST.slowMoLetterbox);
  }

  async function loadServerProject(projectId, autoSeek = true) {
    const J = getJ();
    if (!J || !J.ui || !J.uiApi) return;
    if (!projectId) {
      ST.projectId = null;
      ST.versions = [];
      ST.activeVersion = null;
      ST.activeExportFilename = null;
      ST.hasSourceVideo = false;
      ST.bgVideo = false;
      ST.subjectFocusMode = false;
      loadBgVideoSource(null);
      syncVideoFxUI();
      renderVersionsPanel();
      return;
    }
    const mySeq = ++ST.loadSeq;
    ST.loadingProject = true;
    const sel = $('lcsProjectSelect');
    if (sel) sel.disabled = true;
    hudStart('MỞ DỰ ÁN', `Đang tải dự án "${projectId}"…`, 10, false);

    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}`);
      if (!res.ok) {
        hudFinish('error', 'MỞ DỰ ÁN', `Không tải được dự án: ${projectId}`, 6000);
        toast(`Không tải được dự án: ${projectId}`);
        return;
      }
      const data = await res.json();
      if (mySeq !== ST.loadSeq) return;

      ST.projectId = projectId;
      ST.versions = Array.isArray(data.versions) ? data.versions : [];
      ST.activeVersion = data.activeVersion || null;
      ST.activeExportFilename = data.activeExportFilename || null;
      renderVersionsPanel();
      if (data.project && data.project.meta && data.backdropUrl) {
        data.project.meta.backdropUrl = data.backdropUrl;
      }
      bumpCodeProject(data.project || null);
      ST.hasSourceVideo = Boolean(data.hasSourceVideo && data.sourceVideoUrl);
      if (data.project && data.project.meta) {
        const m = data.project.meta;
        ST.lang = m.language || 'ts';
        ST.preset = m.preset || 'macro-3d-vscode';
        const fc = m.fxConfig || {};
        ST.cameraMode = fc.cameraMode || 'congabuon-gimbal';
        ST.entranceMode = fc.entranceMode || 'congabuon-flow';
        ST.mood = fc.mood || 'auto-dynamic';
        ST.bgVideo = ST.hasSourceVideo ? Boolean(fc.bgVideo !== false) : false;
        ST.videoFxPreset = fc.videoFxPreset || 'neon-ktv';
        ST.layoutZone = fc.layoutZone || 'center-free-tb';
        ST.beatZoom = fc.beatZoom != null ? Number(fc.beatZoom) : 0.45;
        ST.beatFlash = fc.beatFlash != null ? Number(fc.beatFlash) : 0.35;
        ST.scrimAmount = fc.scrimAmount != null ? Number(fc.scrimAmount) : 0.40;
        ST.overlayGlow = fc.overlayGlow != null ? Number(fc.overlayGlow) : 0.75;
        ST.audioPolish = fc.audioPolish || (ST.hasSourceVideo ? 'live-karaoke' : 'off');
        ST.subjectFocusMode = Boolean(fc.subjectFocusMode);
        ST.danceFxPreset = fc.danceFxPreset || 'idol-neon-focus';
        ST.neonAura = fc.neonAura != null ? Number(fc.neonAura) : 0.78;
        ST.ghostTrail = fc.ghostTrail != null ? Number(fc.ghostTrail) : 0.55;
        ST.subjectSpotlight = fc.subjectSpotlight != null ? Number(fc.subjectSpotlight) : 0.65;
        ST.bgBokeh = fc.bgBokeh != null ? Number(fc.bgBokeh) : 0.55;
        ST.autoTrackCam = fc.autoTrackCam !== false;
        ST.slowMoMode = fc.slowMoMode || 'off';
        ST.textBehindSubject = fc.textBehindSubject !== false;
        ST.danceCutMode = fc.danceCutMode || 'highlight';
        const isKinetic = ST.danceFxPreset === 'kinetic-motion-pro';
        const isDreamy = ST.danceFxPreset === 'capcut-dreamy-slowmo';
        const isClean = isKinetic || isDreamy;
        ST.motionBlur = fc.motionBlur != null ? Number(fc.motionBlur) : (isDreamy ? 0.45 : (isKinetic ? 0.55 : 0.0));
        ST.cameraPunch = fc.cameraPunch != null ? Number(fc.cameraPunch) : (isDreamy ? 0.62 : (isKinetic ? 0.68 : 0.45));
        ST.danceTextMode = fc.danceTextMode || (isClean && !ST.textBehindSubject ? 'off' : 'behind');
        ST.slowMoEmphasis = fc.slowMoEmphasis != null ? Number(fc.slowMoEmphasis) : 0;
        ST.slowMoLetterbox = fc.slowMoLetterbox != null ? Boolean(fc.slowMoLetterbox) : false;
        ST.waterRipple = fc.waterRipple != null ? Number(fc.waterRipple) : (isDreamy ? 0.74 : 0);
        ST.snowfall = fc.snowfall != null ? Number(fc.snowfall) : (isDreamy ? 0.80 : 0);
        ST.dreamyBloom = fc.dreamyBloom != null ? Number(fc.dreamyBloom) : (isDreamy ? 0.76 : 0);
        syncCodeControlsUI();
      } else {
        ST.bgVideo = false;
        ST.subjectFocusMode = false;
      }
      loadBgVideoSource(ST.hasSourceVideo ? data.sourceVideoUrl : null);
      syncVideoFxUI();

      hudUpdate(25, 'Đang dựng lời bài hát & hiệu ứng lên sân khấu…');
      if (data.jizuraProject) {
        J.uiApi.applyProject(data.jizuraProject);
        const vm = data.jizuraProject._studioMeta && data.jizuraProject._studioMeta.visualMode;
        if (vm && ['jizura', 'code3d', 'hybrid'].includes(vm)) {
          setVisualMode(vm);
        }
        applyLayoutZoneToJizura(ST.layoutZone, true);
      }

      if (autoSeek && J.ui.plan && J.ui.plan.cuts && J.ui.plan.cuts.length) {
        const c0 = J.ui.plan.cuts.find((c) => c.line >= 0) || J.ui.plan.cuts[0];
        if (c0) J.uiApi.seek(c0.start + Math.min(0.6, (c0.dur || 1) * 0.45));
      }
      J.ui.need = true;

      const fastAudioUrl = data.previewAudioUrl || data.audioUrl;
      if (fastAudioUrl) {
        try {
          const sm = (data.jizuraProject && data.jizuraProject._studioMeta) || {};
          await loadServerAudioFast(projectId, fastAudioUrl, sm, mySeq);
        } catch (audioErr) {
          console.warn('Preview audio load warning:', audioErr);
        }
      }
      if (mySeq !== ST.loadSeq) return;

      if (sel) sel.value = projectId;
      if (autoSeek && J.ui.plan && J.ui.plan.cuts && J.ui.plan.cuts.length) {
        const c0 = J.ui.plan.cuts.find((c) => c.line >= 0) || J.ui.plan.cuts[0];
        if (c0) J.uiApi.seek(c0.start + Math.min(0.6, (c0.dur || 1) * 0.45));
      }
      J.ui.need = true;

      const title = (data.project && data.project.meta && data.project.meta.title) || projectId;
      const nLines = (J.ui.plan && Array.isArray(J.ui.plan.lines) && J.ui.plan.lines.filter((l) => !l.interlude).length) || 0;
      hudFinish('done', 'SẴN SÀNG', `Đã mở "${title}" (${nLines} câu lyrics đã khớp thời gian)`, 4000);
      toast(`Đã mở dự án: ${title}`);
    } catch (err) {
      const msg = err && err.message ? err.message : String(err);
      hudFinish('error', 'MỞ DỰ ÁN', `Lỗi mở dự án: ${msg}`, 7000);
    } finally {
      if (mySeq === ST.loadSeq) {
        ST.loadingProject = false;
        if (sel) sel.disabled = false;
      }
    }
  }

  async function saveCurrentToServer(silent = false) {
    const J = getJ();
    if (!J || !J.ui || !J.ui.project) return null;
    const saveBtn = $('lcsSaveServerBtn');
    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.classList.add('lcs-is-busy');
    }
    if (!silent) {
      hudStart('LƯU SERVER', 'Đang lưu cấu hình hiệu ứng JIZURA + Code 3D lên server…', 35, false);
    }

    try {
      const jp = Object.assign({}, J.ui.project, {
        _studioMeta: Object.assign({}, J.ui.project._studioMeta || {}, {
          projectId: ST.projectId || '',
          visualMode: ST.visualMode,
          durationSec: (J.ui.plan && J.ui.plan.duration) || undefined,
          videoOverlay: ST.hasSourceVideo
            ? {
                bgVideo: Boolean(ST.bgVideo),
                videoFxPreset: ST.videoFxPreset,
                beatZoom: Number(ST.beatZoom),
                beatFlash: Number(ST.beatFlash),
                scrimAmount: Number(ST.scrimAmount),
                overlayGlow: Number(ST.overlayGlow),
                layoutZone: ST.layoutZone,
                audioPolish: ST.audioPolish,
                subjectFocusMode: Boolean(ST.subjectFocusMode),
                danceFxPreset: ST.danceFxPreset,
                neonAura: Number(ST.neonAura),
                ghostTrail: Number(ST.ghostTrail),
                subjectSpotlight: Number(ST.subjectSpotlight),
                bgBokeh: Number(ST.bgBokeh),
                autoTrackCam: Boolean(ST.autoTrackCam),
                slowMoMode: ST.slowMoMode,
                textBehindSubject: Boolean(ST.textBehindSubject),
                danceCutMode: ST.danceCutMode,
                motionBlur: Number(ST.motionBlur),
                cameraPunch: Number(ST.cameraPunch),
                danceTextMode: ST.danceTextMode,
                slowMoEmphasis: Number(ST.slowMoEmphasis),
                slowMoLetterbox: Boolean(ST.slowMoLetterbox),
                waterRipple: Number(ST.waterRipple),
                snowfall: Number(ST.snowfall),
                dreamyBloom: Number(ST.dreamyBloom),
              }
            : undefined,
        }),
      });

      if (ST.projectId) {
        const res = await fetch(`/api/projects/${encodeURIComponent(ST.projectId)}/jizura`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            jizuraProject: jp,
            lang: ST.lang,
            preset: ST.preset,
          }),
        });
        if (!res.ok) throw new Error(await res.text());
        const data = await res.json();
        bumpCodeProject(data.project);
        if (!silent) {
          hudFinish('done', 'ĐÃ LƯU', `Đã lưu đồng bộ dự án "${ST.projectId}"!`, 3200);
          toast('Đã lưu đồng bộ JIZURA + Code 3D!');
        }
        return ST.projectId;
      }

      const fd = new FormData();
      fd.append('jizura_json', JSON.stringify(jp));
      fd.append('lang', ST.lang);
      fd.append('preset', ST.preset);
      if (J.ui.audioFile) fd.append('file', J.ui.audioFile);
      const res = await fetch('/api/projects/from-jizura', { method: 'POST', body: fd });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      ST.projectId = data.projectId;
      bumpCodeProject(data.project);
      await refreshProjectList(false);
      if (!silent) {
        hudFinish('done', 'ĐÃ LƯU', `Đã lưu dự án mới: "${ST.projectId}"`, 3800);
        toast(`Đã tạo & lưu dự án: ${ST.projectId}`);
      }
      return ST.projectId;
    } catch (err) {
      if (!silent) {
        hudFinish('error', 'LỖI LƯU', `Không thể lưu dự án: ${err.message || err}`, 7000);
      }
      throw err;
    } finally {
      if (saveBtn) {
        saveBtn.disabled = false;
        saveBtn.classList.remove('lcs-is-busy');
      }
    }
  }

  function syncCodeControlsUI() {
    const map = [
      ['lcsPresetSel', ST.preset],
      ['lcsLangSel', ST.lang],
      ['lcsCamSel', ST.cameraMode],
      ['lcsEntSel', ST.entranceMode],
      ['lcsMoodSel', ST.mood],
    ];
    map.forEach(([id, val]) => {
      const el = $(id);
      if (el) el.value = val;
    });
  }

  function updateNvencStatus(text, pct, dlUrl, isError) {
    document.querySelectorAll('.lcs-nvenc-status').forEach((box) => {
      box.hidden = false;
      const bar = box.querySelector('.lcs-mini-prog > i');
      const txt = box.querySelector('.lcs-status-text');
      const link = box.querySelector('.lcs-nvenc-dl');
      if (bar) bar.style.width = `${Math.max(0, Math.min(100, pct || 0))}%`;
      if (txt) {
        txt.textContent = text;
        txt.style.color = isError ? 'var(--danger)' : 'var(--muted)';
      }
      if (link) {
        if (dlUrl) {
          link.hidden = false;
          link.href = dlUrl;
        } else {
          link.hidden = true;
        }
      }
    });
  }

  function escHtml(str) {
    return String(str == null ? '' : str).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    }[ch]));
  }

  function formatShortDate(iso) {
    if (!iso) return '';
    return String(iso).replace('T', ' ').slice(0, 16);
  }

  async function fetchAndRenderVersions(pid) {
    if (!pid) {
      ST.versions = [];
      ST.activeVersion = null;
      ST.activeExportFilename = null;
      renderVersionsPanel();
      return;
    }
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(pid)}/versions`);
      if (!res.ok) return;
      const data = await res.json();
      if (pid !== ST.projectId) return;
      ST.versions = Array.isArray(data.versions) ? data.versions : [];
      ST.activeVersion = data.activeVersion || null;
      ST.activeExportFilename = data.activeExportFilename || null;
      renderVersionsPanel();
    } catch {
      // keep existing panel
    }
  }

  async function activateServerVersion(pid, versionId) {
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(pid)}/versions/${encodeURIComponent(versionId)}/activate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ restoreConfig: false }),
      });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      ST.versions = Array.isArray(data.versions) ? data.versions : [];
      ST.activeVersion = data.activeVersion || null;
      ST.activeExportFilename = data.activeExportFilename || null;
      renderVersionsPanel();
      await refreshProjectList(false);
      toast(`Đã đặt ${versionId} làm bản chính (output.mp4)!`);
    } catch (err) {
      toast(`Lỗi kích hoạt ${versionId}: ${err.message || err}`);
    }
  }

  async function deleteServerVersion(pid, versionId) {
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(pid)}/versions/${encodeURIComponent(versionId)}`, {
        method: 'DELETE',
      });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      ST.versions = Array.isArray(data.versions) ? data.versions : [];
      ST.activeVersion = data.activeVersion || null;
      ST.activeExportFilename = data.activeExportFilename || null;
      renderVersionsPanel();
      await refreshProjectList(false);
      toast(`Đã xóa phiên bản ${versionId}!`);
    } catch (err) {
      toast(`Không thể xóa ${versionId}: ${err.message || err}`);
    }
  }

  function syncVersionInputsUI() {
    document.querySelectorAll('.lcs-ver-tag').forEach((inp) => {
      if (inp.value !== ST.versionTag) inp.value = ST.versionTag;
    });
    document.querySelectorAll('.lcs-ver-note').forEach((inp) => {
      if (inp.value !== ST.versionNote) inp.value = ST.versionNote;
    });
    const curNorm = ST.versionTag.trim().toLowerCase();
    document.querySelectorAll('.lcs-ver-chip').forEach((chip) => {
      chip.classList.toggle('is-active', chip.getAttribute('data-tag') === curNorm);
    });
  }

  function renderVersionsPanel() {
    const panels = document.querySelectorAll('.lcs-ver-history');
    if (!panels.length) return;
    panels.forEach((panel) => {
      if (!ST.projectId) {
        panel.hidden = true;
        panel.innerHTML = '';
        return;
      }
      panel.hidden = false;
      const list = Array.isArray(ST.versions) ? ST.versions : [];
      const head =
        `<div class="lcs-ver-hist-head">` +
          `<span>📂 Các phiên bản đã xuất (${list.length})</span>` +
          `<span style="color:var(--muted);font-weight:500">${escHtml(ST.activeVersion || '—')}</span>` +
        `</div>`;
      if (!list.length) {
        panel.innerHTML = head + '<div class="lcs-ver-empty">Chưa có bản MP4 nào. Khi bấm Xuất MP4, hệ thống sẽ tự tạo v01.</div>';
        return;
      }
      const canDelete = list.length > 1;
      const rowsHtml = list.map((v) => {
        const vid = escHtml(v.versionId);
        const fname = escHtml(v.filename);
        const url = escHtml(v.videoUrl || `/api/projects/${encodeURIComponent(ST.projectId)}/versions/${encodeURIComponent(v.versionId)}/video`);
        const sizeStr = `${Number(v.sizeMB || 0).toFixed(1)} MB`;
        const dateStr = escHtml(formatShortDate(v.createdAt));
        const desc = escHtml(v.note || v.diffSummary || '');
        const tagBadge = v.tag ? ` · #${escHtml(v.tag)}` : '';
        const activeBadge = v.isActive ? '<span class="lcs-ver-badge-active">ĐANG DÙNG</span>' : '';
        const actBtn = v.isActive ? '' : `<button type="button" class="lcs-ver-act-btn" data-ver="${vid}">★ Đặt làm bản chính</button>`;
        const delBtn = canDelete ? `<button type="button" class="lcs-ver-del-btn" data-ver="${vid}" title="Xóa phiên bản này">🗑</button>` : '';
        return (
          `<div class="lcs-ver-row${v.isActive ? ' is-active' : ''}">` +
            `<div class="lcs-ver-row-top">` +
              `<span class="lcs-ver-id-wrap"><span>${vid}${tagBadge}</span>${activeBadge}</span>` +
              `<span style="color:var(--muted);font-weight:400">${sizeStr} · ${dateStr}</span>` +
            `</div>` +
            (desc ? `<div class="lcs-ver-note">${desc}</div>` : '') +
            `<div class="lcs-ver-file">${fname}</div>` +
            `<div class="lcs-ver-acts">` +
              `<a class="lcs-ver-dl" href="${url}" download="${fname}" target="_blank">⬇ Tải</a>` +
              actBtn +
              delBtn +
            `</div>` +
          `</div>`
        );
      }).join('');
      panel.innerHTML = head + `<div class="lcs-ver-list">${rowsHtml}</div>`;
      panel.querySelectorAll('.lcs-ver-act-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          void activateServerVersion(ST.projectId, btn.getAttribute('data-ver'));
        });
      });
      panel.querySelectorAll('.lcs-ver-del-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          void deleteServerVersion(ST.projectId, btn.getAttribute('data-ver'));
        });
      });
    });
  }

  async function runServerNvencRender() {
    if (ST.activeJob) {
      toast('Đang xuất video trên server, vui lòng chờ hoặc bấm Hủy trên thanh trạng thái…');
      return;
    }
    const J = getJ();
    if (!J || !J.ui || !J.ui.project) return;
    document.querySelectorAll('.lcs-nvenc-btn').forEach((b) => { b.disabled = true; });
    hudStart('SEEK2MP4 NVENC', 'Đang lưu cấu hình hiệu ứng trước khi xuất MP4 GPU…', 4, false);
    try {
      updateNvencStatus('Đang lưu dự án trước khi xuất NVENC…', 4, null, false);
      const pid = await saveCurrentToServer(true);
      if (!pid) throw new Error('Không thể lưu dự án');

      let startSec = 0;
      let durSec = 0;
      if (J.uiApi && J.uiApi.exportRange) {
        const rng = J.uiApi.exportRange();
        if (rng && rng.t1 > rng.t0) {
          startSec = Number(rng.t0) || 0;
          durSec = Number(rng.t1 - rng.t0) || 0;
        }
      }
      const P = J.ui.project;
      const body = {
        visualMode: ST.visualMode,
        preset: ST.preset,
        fps: Number(P.fps || 60),
        aspect: P.aspect || '9:16',
        mood: ST.mood,
        seed: Number(P.seed || 123456789),
        cameraMode: ST.cameraMode,
        entranceMode: ST.entranceMode,
        renderer: 'seek2mp4',
        workers: 4,
        bgVideo: Boolean(ST.hasSourceVideo && ST.bgVideo),
        videoFxPreset: ST.videoFxPreset,
        layoutZone: ST.layoutZone,
        beatZoom: Number(ST.beatZoom),
        beatFlash: Number(ST.beatFlash),
        scrimAmount: Number(ST.scrimAmount),
        overlayGlow: Number(ST.overlayGlow),
        audioPolish: ST.audioPolish,
        subjectFocusMode: Boolean(ST.hasSourceVideo && ST.subjectFocusMode),
        danceFxPreset: ST.danceFxPreset,
        neonAura: Number(ST.neonAura),
        ghostTrail: Number(ST.ghostTrail),
        subjectSpotlight: Number(ST.subjectSpotlight),
        bgBokeh: Number(ST.bgBokeh),
        autoTrackCam: Boolean(ST.autoTrackCam),
        slowMoMode: ST.slowMoMode,
        textBehindSubject: Boolean(ST.textBehindSubject),
        danceCutMode: ST.danceCutMode,
        motionBlur: Number(ST.motionBlur),
        cameraPunch: Number(ST.cameraPunch),
        danceTextMode: ST.danceTextMode,
        slowMoEmphasis: Number(ST.slowMoEmphasis),
        slowMoLetterbox: Boolean(ST.slowMoLetterbox),
        waterRipple: Number(ST.waterRipple),
        snowfall: Number(ST.snowfall),
        dreamyBloom: Number(ST.dreamyBloom),
        versionTag: ST.versionTag.trim() || null,
        versionNote: ST.versionNote.trim() || '',
      };
      if (startSec > 0) body.start = startSec;
      if (durSec > 0) body.duration = durSec;

      const res = await fetch(`/api/projects/${encodeURIComponent(pid)}/render`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw new Error(await res.text());
      const { job_id } = await res.json();
      ST.activeJob = job_id;
      const startMsg = `Đang khởi động SEEK2MP4 Direct NVENC (${ST.visualMode.toUpperCase()})…`;
      updateNvencStatus(startMsg, 8, null, false);
      hudUpdate(8, startMsg, true);

      while (true) {
        await new Promise((r) => setTimeout(r, 950));
        const jr = await fetch(`/api/jobs/${encodeURIComponent(job_id)}`);
        if (!jr.ok) continue;
        const job = await jr.json();
        if (job.status === 'running') {
          const m = job.message || 'Đang kết xuất khung hình…';
          const p = job.progress || 15;
          updateNvencStatus(m, p, null, false);
          hudUpdate(p, m, true);
        } else if (job.status === 'done') {
          const url = `${job.video_url || `/api/projects/${pid}/video`}?t=${Date.now()}`;
          ST.lastRenderUrl = url;
          ST.versionNote = '';
          syncVersionInputsUI();
          const doneMsg = `Hoàn tất! ${job.message || ''}`;
          updateNvencStatus(doneMsg, 100, url, false);
          hudFinish('done', job.version_id ? `XUẤT ${job.version_id} XONG` : 'XUẤT MP4 XONG', doneMsg, 0, url);
          toast(`Xuất MP4 hoàn tất (${job.version_id || ST.visualMode.toUpperCase()})!`);
          await fetchAndRenderVersions(pid);
          await refreshProjectList(false);
          break;
        } else if (job.status === 'cancelled') {
          const cMsg = job.message || 'Đã hủy xuất MP4.';
          updateNvencStatus(cMsg, 0, null, false);
          hudFinish('cancelled', 'ĐÃ HỦY', cMsg, 5000);
          toast(cMsg);
          break;
        } else if (job.status === 'error') {
          const eMsg = `Lỗi render: ${job.error || job.message}`;
          updateNvencStatus(eMsg, 0, null, true);
          hudFinish('error', 'LỖI RENDER', eMsg, 0);
          toast(eMsg);
          break;
        }
      }
    } catch (err) {
      const msg = err && err.message ? err.message : String(err);
      updateNvencStatus(`Lỗi: ${msg}`, 0, null, true);
      hudFinish('error', 'LỖI RENDER', `Lỗi xuất NVENC: ${msg}`, 0);
      toast(`Lỗi xuất NVENC: ${msg}`);
    } finally {
      ST.activeJob = null;
      document.querySelectorAll('.lcs-nvenc-btn').forEach((b) => { b.disabled = false; });
    }
  }

  /* ---------------- 60fps Renderer Hook (Zero Object Churn) ---------------- */
  function installRendererHook() {
    const J = getJ();
    if (!J || !J.ui || !J.ui.renderer || J.ui.renderer.__lcsPatched) return;
    const origFrame = J.ui.renderer.frame.bind(J.ui.renderer);
    J.ui.renderer.__lcsPatched = true;
    J.ui.renderer.frame = function patchedFrame(ctx, plan, t, opt) {
      const isMainView = ctx && ctx.canvas && ctx.canvas.id === 'view';
      if (!isMainView) {
        return origFrame(ctx, plan, t, opt);
      }

      if (ST.visualMode === 'jizura') {
        if (ST.overlayEl && !ST.overlayEl.hidden) ST.overlayEl.hidden = true;
        if (ST.bgVideo && ST.hasSourceVideo && ST.bgVideoEl && ST.bgVideoEl.readyState >= 2) {
          const cw = ctx.canvas.width;
          const ch = ctx.canvas.height;
          const v = ST.bgVideoEl;
          try {
            if (J.ui.playing) {
              if (v.paused) v.play().catch(() => {});
              if (Math.abs(v.currentTime - t) > 0.25) v.currentTime = t;
            } else {
              if (!v.paused) v.pause();
              if (Math.abs(v.currentTime - t) > 0.08) v.currentTime = Math.max(0, Math.min(v.duration || t, t));
            }
          } catch {
            // ignore seek/play races
          }

          if (!ST.bgFgCanvas) {
            ST.bgFgCanvas = document.createElement('canvas');
            ST.bgFgCtx = ST.bgFgCanvas.getContext('2d', { alpha: true });
          }
          if (ST.bgFgCanvas.width !== cw || ST.bgFgCanvas.height !== ch) {
            ST.bgFgCanvas.width = cw;
            ST.bgFgCanvas.height = ch;
          }

          const isKaraokeBottom = ST.subjectFocusMode && ST.danceTextMode === 'karaoke-bottom';
          const hideDanceText = ST.subjectFocusMode && (ST.danceTextMode === 'off' || isKaraokeBottom || !ST.textBehindSubject);
          if (hideDanceText) {
            ST.bgFgCtx.setTransform(1, 0, 0, 1, 0, 0);
            ST.bgFgCtx.clearRect(0, 0, cw, ch);
          } else {
            // High-contrast guard for preview schemes without mutating original plan permanently
            const origSchemes = plan && plan.style && Array.isArray(plan.style.schemes) ? plan.style.schemes : null;
            if (origSchemes && J.lum) {
              plan.style.schemes = origSchemes.map((sc) => {
                const o = Object.assign({}, sc);
                if (J.lum(o.fg || '#FFFFFF') < 0.62) { o.fg = '#FFFFFF'; o.sub = '#E5EDFF'; }
                return o;
              });
            }
            try {
              origFrame(ST.bgFgCtx, plan, t, Object.assign({}, opt || {}, { transparent: true, noTrans: true }));
            } finally {
              if (origSchemes) plan.style.schemes = origSchemes;
            }
          }

          ctx.save();
          ctx.setTransform(1, 0, 0, 1, 0, 0);
          ctx.globalAlpha = 1;
          ctx.globalCompositeOperation = 'source-over';
          ctx.fillStyle = '#06070c';
          ctx.fillRect(0, 0, cw, ch);

          const vw = v.videoWidth || cw;
          const vh = v.videoHeight || ch;
          const scCover = Math.max(cw / vw, ch / vh);
          const dw = vw * scCover;
          const dh = vh * scCover;
          ctx.filter = PREVIEW_CSS_FILTERS[ST.videoFxPreset] || 'none';
          try {
            ctx.drawImage(v, (cw - dw) / 2, (ch - dh) / 2, dw, dh);
          } catch {
            // frame not decoded yet
          }
          ctx.filter = 'none';

          if (ST.scrimAmount > 0.01) {
            const topA = (0.50 * ST.scrimAmount).toFixed(3);
            const botA = (0.56 * ST.scrimAmount).toFixed(3);
            const gTop = ctx.createLinearGradient(0, 0, 0, ch * 0.28);
            gTop.addColorStop(0, `rgba(4,6,14,${topA})`);
            gTop.addColorStop(1, 'rgba(4,6,14,0)');
            ctx.fillStyle = gTop;
            ctx.fillRect(0, 0, cw, ch * 0.28);
            const gBot = ctx.createLinearGradient(0, ch * 0.72, 0, ch);
            gBot.addColorStop(0, 'rgba(4,6,14,0)');
            gBot.addColorStop(1, `rgba(4,6,14,${botA})`);
            ctx.fillStyle = gBot;
            ctx.fillRect(0, ch * 0.72, cw, ch * 0.28);
          }

          if (ST.subjectFocusMode && ST.dreamyBloom > 0.02) {
            ctx.save();
            const bloomA = (0.14 * ST.dreamyBloom).toFixed(3);
            ctx.fillStyle = `rgba(255,214,205,${bloomA})`;
            ctx.globalCompositeOperation = 'screen';
            ctx.fillRect(0, 0, cw, ch);
            const gLeak = ctx.createRadialGradient(cw * 0.15, ch * 0.12, 0, cw * 0.15, ch * 0.12, Math.max(cw, ch) * 0.72);
            gLeak.addColorStop(0, `rgba(255,176,120,${(0.22 * ST.dreamyBloom).toFixed(3)})`);
            gLeak.addColorStop(1, 'rgba(255,176,120,0)');
            ctx.fillStyle = gLeak;
            ctx.fillRect(0, 0, cw, ch);
            ctx.restore();
          }

          if (ST.subjectFocusMode && ST.snowfall > 0.02) {
            ctx.save();
            const sAmt = Math.max(0, Math.min(1, ST.snowfall));
            for (let k = 0; k < 34; k++) {
              const seed = (k * 2654435761) >>> 0;
              const bx = ((seed & 0xFF) / 255);
              const by = (((seed >>> 8) & 0xFF) / 255);
              const spd = 0.045 + (((seed >>> 16) & 0xFF) / 255) * 0.075;
              const px = ((bx + 0.018 * Math.sin(t * 0.9 + k * 1.7)) % 1 + 1) % 1;
              const py = ((by + t * spd) % 1.06) - 0.03;
              const r = (k % 5 === 0) ? Math.max(2.0, cw * 0.0055) : Math.max(1.1, cw * 0.0028);
              const alpha = ((k % 5 === 0) ? 0.58 : 0.72) * sAmt;
              ctx.fillStyle = `rgba(255,250,252,${alpha.toFixed(3)})`;
              ctx.beginPath();
              ctx.arc(px * cw, py * ch, r, 0, Math.PI * 2);
              ctx.fill();
            }
            ctx.restore();
          }

          if (isKaraokeBottom) {
            const kLines = (ST.codeProject && ST.codeProject.meta && Array.isArray(ST.codeProject.meta.karaokeCues))
              ? ST.codeProject.meta.karaokeCues
              : ((plan && Array.isArray(plan.lines)) ? plan.lines.filter((l) => !l.interlude && l.text) : []);
            const activeCue = kLines.find((c) => {
              const s = c.startMs != null ? c.startMs / 1000 : Number(c.start || 0);
              const e = c.endMs != null ? c.endMs / 1000 : Number(c.end || (s + 2));
              return t >= s - 0.10 && t <= e + 0.16;
            });
            if (activeCue) {
              const txt = String(activeCue.text || activeCue.lyricSource || '').trim();
              if (txt) {
                const s = activeCue.startMs != null ? activeCue.startMs / 1000 : Number(activeCue.start || 0);
                const e = activeCue.endMs != null ? activeCue.endMs / 1000 : Number(activeCue.end || (s + 2));
                const prog = Math.max(0, Math.min(1, (t - s) / Math.max(0.1, e - s)));
                let px = Math.max(14, Math.round(cw * 0.046));
                ctx.font = `700 ${px}px "Liberation Sans", "DejaVu Sans", Arial, sans-serif`;
                while (ctx.measureText(txt).width > cw * 0.86 && px > 12) {
                  px -= 2;
                  ctx.font = `700 ${px}px "Liberation Sans", "DejaVu Sans", Arial, sans-serif`;
                }
                const tw = ctx.measureText(txt).width;
                const tx = cw * 0.5;
                const ty = ch * 0.862;
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.lineJoin = 'round';
                ctx.lineWidth = Math.max(2, Math.round(cw * 0.006));
                ctx.strokeStyle = 'rgba(12,14,20,0.92)';
                ctx.shadowColor = 'rgba(0,0,0,0.72)';
                ctx.shadowBlur = Math.max(4, Math.round(cw * 0.012));
                ctx.strokeText(txt, tx, ty);
                ctx.fillStyle = 'rgba(255,255,255,0.88)';
                ctx.fillText(txt, tx, ty);
                ctx.save();
                ctx.beginPath();
                ctx.rect(tx - tw * 0.5 - 4, ty - px, (tw + 8) * prog, px * 2);
                ctx.clip();
                const isRose = ST.danceFxPreset === 'capcut-dreamy-slowmo';
                ctx.shadowColor = isRose ? 'rgba(255,192,182,0.48)' : 'rgba(255,215,110,0.45)';
                ctx.fillStyle = isRose ? '#FFE4CD' : '#FFE68C';
                ctx.fillText(txt, tx, ty);
                ctx.restore();
              }
            }
          } else {
            ctx.shadowColor = 'rgba(0,0,0,0.86)';
            ctx.shadowBlur = Math.max(4, Math.round(ch * 0.008));
            ctx.drawImage(ST.bgFgCanvas, 0, 0);
            ctx.shadowBlur = 0;
          }
          ctx.restore();
          return;
        }
        return origFrame(ctx, plan, t, opt);
      }

      syncOverlayBox(false);

      const embed = window.LCSStageEmbed;
      if (ST.overlayEl) {
        if (ST.overlayEl.hidden) ST.overlayEl.hidden = false;
        if (embed) embed.mount(ST.overlayEl);
      }

      const cw = ctx.canvas.width;
      const ch = ctx.canvas.height;

      if (ST.visualMode === 'code3d') {
        ctx.save();
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.globalAlpha = 1;
        ctx.globalCompositeOperation = 'source-over';
        ctx.fillStyle = '#05070e';
        ctx.fillRect(0, 0, cw, ch);
        ctx.restore();
      } else {
        const cut = J.cutAt ? J.cutAt(plan, t) : null;
        const schemes = (plan && plan.style && plan.style.schemes) || [{ bg: '#05070e' }];
        const sc = schemes[(cut ? (cut.scheme || 0) : 0) % schemes.length] || schemes[0] || { bg: '#05070e' };
        ctx.save();
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.globalAlpha = 1;
        ctx.globalCompositeOperation = 'source-over';
        if (plan.keyBg && plan.keyBg !== 'off') {
          ctx.fillStyle = '#000000';
          ctx.fillRect(0, 0, cw, ch);
        } else {
          ctx.fillStyle = sc.bg || '#05070e';
          ctx.fillRect(0, 0, cw, ch);
          const g = ctx.createRadialGradient(cw / 2, ch * 0.45, 0, cw / 2, ch / 2, Math.hypot(cw, ch) * 0.6);
          const lum = J.lum ? J.lum(sc.bg || '#05070e') : 0.1;
          g.addColorStop(0, lum < 0.5 ? 'rgba(255,255,255,0.045)' : 'rgba(255,255,255,0.10)');
          g.addColorStop(1, 'rgba(0,0,0,0)');
          ctx.fillStyle = g;
          ctx.fillRect(0, 0, cw, ch);
        }
        ctx.restore();

        if (!ST.hybridCanvas) {
          ST.hybridCanvas = document.createElement('canvas');
          ST.hybridCtx = ST.hybridCanvas.getContext('2d');
        }
        if (ST.hybridCanvas.width !== cw || ST.hybridCanvas.height !== ch) {
          ST.hybridCanvas.width = cw;
          ST.hybridCanvas.height = ch;
        }
        origFrame(ST.hybridCtx, plan, t, Object.assign({}, opt || {}, { transparent: true, layer: 'back' }));
        ctx.save();
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.globalCompositeOperation = 'source-over';
        ctx.globalAlpha = 1;
        ctx.drawImage(ST.hybridCanvas, 0, 0);
        ctx.restore();
      }

      if (embed) {
        embed.update({
          project: getCachedRenderProject(),
          mode: ST.visualMode,
          timeSec: t,
        });
      }
    };
  }

  /* ---------------- Event-Driven Sync & JIZURA Hook Bindings ---------------- */
  function bindMutationListeners() {
    const onEdit = (delay = 420) => {
      if (ST.loadingProject) return;
      ST.cachedRenderKey = '';
      if (ST.visualMode !== 'jizura') {
        scheduleTranspileSync(delay);
      }
    };

    ['lyrics', 'songTitle', 'songArtist'].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener('input', () => onEdit(450));
    });
    ['bpm', 'offset', 'lineScale', 'snap', 'outAspect', 'eAspect', 'outFps', 'eFps'].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener('change', () => onEdit(220));
    });
    ['btnResetTimes', 'btnClearLyrics', 'btnUndoEdit', 'btnAutoSync'].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener('click', () => setTimeout(() => onEdit(180), 30));
    });
    const tl = $('timeline');
    if (tl) {
      tl.addEventListener('pointerup', () => onEdit(250));
      tl.addEventListener('dblclick', () => onEdit(250));
    }
    const ll = $('lineList');
    if (ll) {
      ll.addEventListener('change', () => onEdit(250));
      ll.addEventListener('input', () => onEdit(450));
    }
    const fileLrc = $('fileLrc');
    if (fileLrc) {
      fileLrc.addEventListener('change', () => setTimeout(() => onEdit(250), 120));
    }

    const J = getJ();
    if (J && J.uiApi) {
      const origLoadAudio = J.uiApi.loadAudioFile;
      if (typeof origLoadAudio === 'function' && !origLoadAudio.__lcsWrapped) {
        const wrappedLoad = async (file, restored) => {
          if (!ST.loadingProject && file) {
            ST.projectId = null;
            const sel = $('lcsProjectSelect');
            if (sel) sel.value = '';
            hudStart('NẠP NHẠC LOCAL', `Đang giải mã & phân tích nhịp "${file.name}"…`, 25, false);
          }
          try {
            const ok = await origLoadAudio(file, restored);
            if (!ST.loadingProject && file) {
              if (ok) {
                bumpCodeProject(null);
                hudFinish('done', 'NHẠC SẴN SÀNG', `Đã nạp "${file.name}" (${J.ui.audio ? J.ui.audio.bpm + ' BPM' : ''})`, 3500);
              } else {
                hudFinish('error', 'LỖI NHẠC', `Không thể đọc file âm thanh "${file.name}"`, 5000);
              }
            }
            return ok;
          } catch (err) {
            if (!ST.loadingProject) {
              hudFinish('error', 'LỖI NHẠC', `Lỗi giải mã nhạc: ${err.message || err}`, 5000);
            }
            throw err;
          }
        };
        wrappedLoad.__lcsWrapped = true;
        J.uiApi.loadAudioFile = wrappedLoad;
      }
    }
  }

  function injectUI() {
    if ($('lcsModeSwitcher')) return;

    stripLegacyAiControls();

    // 0. Global Studio Activity & Progress Bar right beneath header.bar
    const headerBar = document.querySelector('header.bar');
    if (headerBar && headerBar.parentNode) {
      const hud = document.createElement('div');
      hud.id = 'lcsGlobalHud';
      hud.className = 'lcs-global-hud';
      hud.dataset.state = 'running';
      hud.hidden = true;
      hud.innerHTML =
        '<div class="lcs-hud-main">' +
          '<span class="lcs-hud-spin" aria-hidden="true"></span>' +
          '<span id="lcsHudTag" class="lcs-hud-tag">STUDIO</span>' +
          '<span id="lcsHudMsg" class="lcs-hud-msg">Sẵn sàng</span>' +
          '<div class="lcs-hud-meta">' +
            '<span id="lcsHudPct" class="lcs-hud-pct">0%</span>' +
            '<span id="lcsHudElapsed" class="lcs-hud-elapsed">00:00</span>' +
            '<a id="lcsHudDl" class="lcs-hud-dl" href="#" target="_blank" download hidden>⬇ Tải MP4</a>' +
            '<button type="button" id="lcsHudCancel" class="ghost small lcs-hud-cancel" hidden>✕ Hủy xuất</button>' +
            '<button type="button" id="lcsHudClose" class="ghost small lcs-hud-close" title="Ẩn thanh tiến trình">✕</button>' +
          '</div>' +
        '</div>' +
        '<div class="lcs-hud-track"><div id="lcsHudFill" class="lcs-hud-fill"></div></div>';
      headerBar.insertAdjacentElement('afterend', hud);

      $('lcsHudCancel').addEventListener('click', () => { void cancelActiveServerJob(); });
      $('lcsHudClose').addEventListener('click', () => { setHudVisible(false); });
    }

    // 1. Header Unified Project Bar (with instant Refresh button for projects prepared by Antigravity)
    if (headerBar) {
      const box = document.createElement('div');
      box.className = 'lcs-header-bar';
      box.innerHTML =
        '<span class="lcs-badge-v4">V4.1 · STUDIO</span>' +
        '<select id="lcsProjectSelect" aria-label="Dự án Studio" title="Chọn dự án do Antigravity chuẩn bị sẵn"><option value="">— Dự án mới —</option></select>' +
        '<button type="button" id="lcsRefreshProjBtn" class="ghost small" title="Làm mới danh sách & nạp lại dự án mới nhất từ Antigravity">↻</button>' +
        '<button type="button" id="lcsSaveServerBtn" class="ghost small" title="Lưu cấu hình hiệu ứng JIZURA & Code 3D lên server">Lưu Server</button>';
      const acts = headerBar.querySelector('.acts');
      if (acts) headerBar.insertBefore(box, acts);
      else headerBar.appendChild(box);

      $('lcsProjectSelect').addEventListener('change', (e) => {
        if (!e.target.value) {
          ST.projectId = null;
          toast('Đã chuyển sang chế độ Dự án mới (Local)');
          return;
        }
        void loadServerProject(e.target.value, true);
      });
      $('lcsRefreshProjBtn').addEventListener('click', () => {
        void refreshProjectList(true);
      });
      $('lcsSaveServerBtn').addEventListener('click', () => {
        saveCurrentToServer(false).catch((err) => toast(`Lỗi lưu server: ${err.message}`));
      });
    }

    // 2. Visual Mode Switcher + Viewport Overlay
    const viewport = $('viewport');
    if (viewport) {
      const switcher = document.createElement('div');
      switcher.id = 'lcsModeSwitcher';
      switcher.className = 'lcs-mode-switcher';
      switcher.innerHTML =
        '<button type="button" class="lcs-mode-btn is-active" data-vmode="jizura">✦ JIZURA Motion (1.715 kiểu)</button>' +
        '<button type="button" class="lcs-mode-btn" data-vmode="code3d">⟨/⟩ Lyrics Code 3D</button>' +
        '<button type="button" class="lcs-mode-btn" data-vmode="hybrid">◈ Kết hợp Hybrid</button>' +
        '<span class="lcs-mode-hint">Chung lời · Timeline · Audio</span>';
      viewport.parentNode.insertBefore(switcher, viewport);
      switcher.querySelectorAll('.lcs-mode-btn').forEach((btn) => {
        btn.addEventListener('click', () => setVisualMode(btn.getAttribute('data-vmode')));
      });

      const ov = document.createElement('div');
      ov.id = 'lcs-stage-overlay';
      ov.hidden = true;
      viewport.appendChild(ov);
      ST.overlayEl = ov;

      if (typeof ResizeObserver !== 'undefined') {
        const ro = new ResizeObserver(() => syncOverlayBox(false));
        ro.observe(viewport);
        const view = $('view');
        if (view) ro.observe(view);
      }
    }

    // 3. Right Column Code 3D Inspector Panel
    const colRight = document.querySelector('.col-right');
    if (colRight) {
      const panel = document.createElement('div');
      panel.id = 'lcsCodePanel';
      panel.className = 'lcs-code-panel';
      panel.hidden = true;
      const optHtml = (arr) => arr.map(([v, l]) => `<option value="${v}">${l}</option>`).join('');
      panel.innerHTML =
        '<div class="lcs-code-panel-h">' +
          '<span>⟨/⟩ CẤU HÌNH LYRICS CODE 3D</span>' +
          '<button type="button" id="lcsCodeOmakaseBtn" class="ghost small" title="Đổi bố cục/màu/camera Code 3D">🎲 Omakase Code</button>' +
        '</div>' +
        '<div class="lcs-code-grid">' +
          `<label>Preset IDE<select id="lcsPresetSel">${optHtml(PRESETS)}</select></label>` +
          '<label>Ngôn ngữ<select id="lcsLangSel"><option value="ts">TypeScript (.ts)</option><option value="py">Python (.py)</option></select></label>' +
          `<label>Camera Gimbal<select id="lcsCamSel">${optHtml(CAMERAS)}</select></label>` +
          `<label>Hiệu ứng gõ<select id="lcsEntSel">${optHtml(ENTRANCES)}</select></label>` +
          `<label style="grid-column:span 2">Mood FX Code 3D<select id="lcsMoodSel">${optHtml(MOODS)}</select></label>` +
        '</div>';
      colRight.insertBefore(panel, colRight.firstChild);

      // 3b. Footage FX Direct Video Overlay Inspector Panel
      const vfxPanel = document.createElement('div');
      vfxPanel.id = 'lcsVideoFxPanel';
      vfxPanel.className = 'lcs-vfx-panel';
      vfxPanel.hidden = !ST.hasSourceVideo;
      vfxPanel.innerHTML =
        '<div class="lcs-vfx-panel-h">' +
          '<span>🎬 HIỆU ỨNG EDIT VIDEO GỐC (FOOTAGE FX)</span>' +
          '<span class="lcs-vfx-badge">RGBA</span>' +
        '</div>' +
        '<label class="lcs-vfx-toggle"><input type="checkbox" id="lcsBgVideoChk" /> Ghép thẳng JIZURA lên Video gốc</label>' +
        '<div class="lcs-vfx-grid">' +
          `<label>Preset Màu & Ánh Sáng<select id="lcsVideoFxPresetSel">${optHtml(VIDEO_FX_PRESETS)}</select></label>` +
          `<label>Vùng Bố Cục Chữ<select id="lcsLayoutZoneSel">${optHtml(LAYOUT_ZONES)}</select></label>` +
          `<label style="grid-column:span 2">Xử lý Âm Thanh<select id="lcsAudioPolishSel">${optHtml(AUDIO_POLISH_OPTS)}</select></label>` +
        '</div>' +
        '<div class="lcs-vfx-sliders">' +
          '<label><span><b>Beat Zoom</b><i id="lcsBeatZoomVal">45%</i></span><input type="range" id="lcsBeatZoomRange" min="0" max="100" value="45" /></label>' +
          '<label><span><b>Drop Flash</b><i id="lcsBeatFlashVal">35%</i></span><input type="range" id="lcsBeatFlashRange" min="0" max="100" value="35" /></label>' +
          '<label><span><b>Neon Glow</b><i id="lcsOverlayGlowVal">75%</i></span><input type="range" id="lcsOverlayGlowRange" min="0" max="100" value="75" /></label>' +
          '<label><span><b>Scrim Nổi Chữ</b><i id="lcsScrimVal">40%</i></span><input type="range" id="lcsScrimRange" min="0" max="100" value="40" /></label>' +
        '</div>' +
        '<div class="lcs-dance-sub">' +
          '<div class="lcs-dance-sub-h">' +
            '<span>✨ SUBJECT FOCUS & DANCE SLOW-MO</span>' +
            '<span class="lcs-dance-badge">2.5D AI</span>' +
          '</div>' +
          '<label class="lcs-vfx-toggle"><input type="checkbox" id="lcsSubjectFocusChk" /> Tách nhân vật 2.5D (0% che mặt/người)</label>' +
          '<div id="lcsDanceOpts" class="lcs-dance-opts" hidden>' +
            '<div class="lcs-vfx-grid">' +
              `<label style="grid-column:span 2">Preset Tập Trung Nhân Vật<select id="lcsDancePresetSel">${optHtml(DANCE_FX_PRESETS)}</select></label>` +
              `<label>Slow-Motion<select id="lcsSlowMoSel">${optHtml(SLOWMO_MODES)}</select></label>` +
              `<label>Chế Độ Cắt<select id="lcsDanceCutSel">${optHtml(DANCE_CUT_MODES)}</select></label>` +
              `<label style="grid-column:span 2">Chế Độ Chữ<select id="lcsDanceTextSel">${optHtml(DANCE_TEXT_MODES)}</select></label>` +
            '</div>' +
            '<div class="lcs-dance-checks">' +
              '<label class="lcs-vfx-toggle"><input type="checkbox" id="lcsTextBehindChk" checked /> Chữ sau lưng</label>' +
              '<label class="lcs-vfx-toggle"><input type="checkbox" id="lcsAutoTrackChk" checked /> Bám nhân vật</label>' +
              '<label class="lcs-vfx-toggle"><input type="checkbox" id="lcsSlowMoLetterboxChk" checked /> Thanh Cinema Slow-Mo</label>' +
            '</div>' +
            '<div class="lcs-vfx-sliders">' +
              '<label><span><b>Gợn Sóng (Ripple)</b><i id="lcsWaterRippleVal">74%</i></span><input type="range" id="lcsWaterRippleRange" min="0" max="100" value="74" /></label>' +
              '<label><span><b>Tuyết Rơi (Snow)</b><i id="lcsSnowfallVal">80%</i></span><input type="range" id="lcsSnowfallRange" min="0" max="100" value="80" /></label>' +
              '<label><span><b>Màu Thơ Mộng (Bloom)</b><i id="lcsDreamyBloomVal">76%</i></span><input type="range" id="lcsDreamyBloomRange" min="0" max="100" value="76" /></label>' +
              '<label><span><b>Nhấn Mạnh Slow-Mo</b><i id="lcsSlowMoEmphasisVal">0%</i></span><input type="range" id="lcsSlowMoEmphasisRange" min="0" max="100" value="0" /></label>' +
              '<label><span><b>Motion Blur</b><i id="lcsMotionBlurVal">45%</i></span><input type="range" id="lcsMotionBlurRange" min="0" max="100" value="45" /></label>' +
              '<label><span><b>Camera Punch</b><i id="lcsCameraPunchVal">62%</i></span><input type="range" id="lcsCameraPunchRange" min="0" max="100" value="62" /></label>' +
              '<label><span><b>Neon Aura</b><i id="lcsNeonAuraVal">0%</i></span><input type="range" id="lcsNeonAuraRange" min="0" max="100" value="0" /></label>' +
              '<label><span><b>Ghost Trail</b><i id="lcsGhostTrailVal">0%</i></span><input type="range" id="lcsGhostTrailRange" min="0" max="100" value="0" /></label>' +
              '<label><span><b>Spotlight</b><i id="lcsSpotlightVal">24%</i></span><input type="range" id="lcsSpotlightRange" min="0" max="100" value="24" /></label>' +
              '<label><span><b>BG Bokeh</b><i id="lcsBgBokehVal">28%</i></span><input type="range" id="lcsBgBokehRange" min="0" max="100" value="28" /></label>' +
            '</div>' +
          '</div>' +
        '</div>';
      colRight.insertBefore(vfxPanel, panel);

      const triggerVfxRedraw = (replan = false) => {
        syncVideoFxUI();
        if (replan) applyLayoutZoneToJizura(ST.layoutZone, true);
        const J = getJ();
        if (J && J.ui) J.ui.need = true;
      };
      $('lcsBgVideoChk').addEventListener('change', (e) => {
        ST.bgVideo = Boolean(e.target.checked);
        triggerVfxRedraw(true);
      });
      $('lcsVideoFxPresetSel').addEventListener('change', (e) => {
        ST.videoFxPreset = e.target.value;
        triggerVfxRedraw(false);
      });
      $('lcsLayoutZoneSel').addEventListener('change', (e) => {
        ST.layoutZone = e.target.value;
        triggerVfxRedraw(true);
      });
      $('lcsAudioPolishSel').addEventListener('change', (e) => {
        ST.audioPolish = e.target.value;
        triggerVfxRedraw(false);
      });
      $('lcsSubjectFocusChk').addEventListener('change', (e) => {
        ST.subjectFocusMode = Boolean(e.target.checked);
        if (ST.subjectFocusMode) ST.bgVideo = true;
        triggerVfxRedraw(false);
      });
      $('lcsDancePresetSel').addEventListener('change', (e) => {
        ST.danceFxPreset = e.target.value;
        if (ST.danceFxPreset === 'capcut-dreamy-slowmo') {
          ST.neonAura = 0;
          ST.ghostTrail = 0;
          ST.subjectSpotlight = 0.24;
          ST.bgBokeh = 0.28;
          ST.motionBlur = 0.45;
          ST.cameraPunch = 0.62;
          ST.slowMoMode = 'optical-flow-60fps';
          ST.slowMoEmphasis = 0;
          ST.slowMoLetterbox = false;
          ST.waterRipple = 0.74;
          ST.snowfall = 0.80;
          ST.dreamyBloom = 0.76;
          const hasLyrics = Boolean(ST.codeProject && ST.codeProject.meta && Array.isArray(ST.codeProject.meta.karaokeCues) && ST.codeProject.meta.karaokeCues.length > 0);
          if (hasLyrics) {
            ST.danceTextMode = 'karaoke-bottom';
            ST.textBehindSubject = false;
          } else if (ST.danceTextMode !== 'karaoke-bottom') {
            ST.danceTextMode = 'off';
            ST.textBehindSubject = false;
          }
        } else if (ST.danceFxPreset === 'kinetic-motion-pro') {
          ST.neonAura = 0;
          ST.ghostTrail = 0;
          ST.subjectSpotlight = 0.28;
          ST.bgBokeh = 0.26;
          ST.motionBlur = 0.55;
          ST.cameraPunch = 0.68;
          ST.danceTextMode = 'off';
          ST.textBehindSubject = false;
          ST.slowMoMode = 'optical-flow-60fps';
          ST.slowMoEmphasis = 0;
          ST.slowMoLetterbox = false;
          ST.waterRipple = 0;
          ST.snowfall = 0;
          ST.dreamyBloom = 0;
        }
        triggerVfxRedraw(false);
      });
      $('lcsSlowMoSel').addEventListener('change', (e) => {
        ST.slowMoMode = e.target.value;
        triggerVfxRedraw(false);
      });
      $('lcsDanceCutSel').addEventListener('change', (e) => {
        ST.danceCutMode = e.target.value;
        triggerVfxRedraw(false);
      });
      $('lcsDanceTextSel').addEventListener('change', (e) => {
        ST.danceTextMode = e.target.value;
        if (ST.danceTextMode === 'off' || ST.danceTextMode === 'karaoke-bottom') ST.textBehindSubject = false;
        else ST.textBehindSubject = true;
        triggerVfxRedraw(false);
      });
      $('lcsTextBehindChk').addEventListener('change', (e) => {
        ST.textBehindSubject = Boolean(e.target.checked);
        if (!ST.textBehindSubject) ST.danceTextMode = 'off';
        else if (ST.danceTextMode === 'off') ST.danceTextMode = 'behind';
        triggerVfxRedraw(false);
      });
      $('lcsAutoTrackChk').addEventListener('change', (e) => {
        ST.autoTrackCam = Boolean(e.target.checked);
        triggerVfxRedraw(false);
      });
      $('lcsSlowMoLetterboxChk').addEventListener('change', (e) => {
        ST.slowMoLetterbox = Boolean(e.target.checked);
        triggerVfxRedraw(false);
      });
      [
        ['lcsBeatZoomRange', 'beatZoom'],
        ['lcsBeatFlashRange', 'beatFlash'],
        ['lcsOverlayGlowRange', 'overlayGlow'],
        ['lcsScrimRange', 'scrimAmount'],
        ['lcsWaterRippleRange', 'waterRipple'],
        ['lcsSnowfallRange', 'snowfall'],
        ['lcsDreamyBloomRange', 'dreamyBloom'],
        ['lcsSlowMoEmphasisRange', 'slowMoEmphasis'],
        ['lcsMotionBlurRange', 'motionBlur'],
        ['lcsCameraPunchRange', 'cameraPunch'],
        ['lcsNeonAuraRange', 'neonAura'],
        ['lcsGhostTrailRange', 'ghostTrail'],
        ['lcsSpotlightRange', 'subjectSpotlight'],
        ['lcsBgBokehRange', 'bgBokeh'],
      ].forEach(([id, key]) => {
        $(id).addEventListener('input', (e) => {
          ST[key] = Math.max(0, Math.min(1, Number(e.target.value || 0) / 100));
          triggerVfxRedraw(false);
        });
      });
      syncVideoFxUI();

      const onChangeCode = () => {
        const prevLang = ST.lang;
        const prevPreset = ST.preset;
        ST.preset = $('lcsPresetSel').value;
        ST.lang = $('lcsLangSel').value;
        ST.cameraMode = $('lcsCamSel').value;
        ST.entranceMode = $('lcsEntSel').value;
        ST.mood = $('lcsMoodSel').value;
        ST.cachedRenderKey = '';
        const J = getJ();
        if (J && J.ui) J.ui.need = true;
        if (ST.lang !== prevLang || ST.preset !== prevPreset) {
          scheduleTranspileSync(140);
        }
      };
      ['lcsPresetSel', 'lcsLangSel', 'lcsCamSel', 'lcsEntSel', 'lcsMoodSel'].forEach((id) => {
        $(id).addEventListener('change', onChangeCode);
      });

      $('lcsCodeOmakaseBtn').addEventListener('click', async () => {
        const btn = $('lcsCodeOmakaseBtn');
        if (btn) btn.disabled = true;
        hudStart('OMAKASE 3D', 'Đang đạo diễn lại góc quay Gimbal & hiệu ứng Code 3D…', 40, false);
        try {
          const pid = ST.projectId || await saveCurrentToServer(true);
          if (!pid) return;
          const res = await fetch(`/api/projects/${encodeURIComponent(pid)}/omakase`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              mood: ST.mood,
              fxConfig: {
                cameraMode: ST.cameraMode,
                entranceMode: ST.entranceMode,
                visualMode: ST.visualMode,
              },
            }),
          });
          if (res.ok) {
            const data = await res.json();
            bumpCodeProject(data.project);
            const J = getJ();
            if (J && J.ui) J.ui.need = true;
            hudFinish('done', 'OMAKASE 3D', 'Đã đổi bố cục & chuyển động camera Code 3D!', 3000);
            toast('Đã đổi cảnh Code 3D (Omakase)!');
          } else {
            throw new Error(await res.text());
          }
        } catch (err) {
          hudFinish('error', 'OMAKASE 3D', `Lỗi Omakase Code: ${err.message}`, 5000);
          toast(`Lỗi Omakase Code: ${err.message}`);
        } finally {
          if (btn) btn.disabled = false;
        }
      });
      syncCodeControlsUI();
    }

    // 4. Server SEEK2MP4 Direct NVENC Export buttons (both Easy & Pro export tabs)
    const exportTargets = [
      document.querySelector('#easyPanel .outbtns'),
      document.querySelector('[data-pane="out"] .outbtns'),
    ];
    exportTargets.forEach((container) => {
      if (!container) return;
      const verForm = document.createElement('div');
      verForm.className = 'lcs-ver-form';
      verForm.innerHTML =
        '<div class="lcs-ver-form-title">🏷 ĐẶT TÊN PHIÊN BẢN XUẤT (v01, v02, v03…)</div>' +
        '<div class="lcs-ver-inputs">' +
          '<input type="text" class="lcs-ver-tag" maxlength="28" placeholder="Nhãn phiên bản (vd: final, karaoke, sua-loi…)" />' +
          '<input type="text" class="lcs-ver-note" maxlength="140" placeholder="Ghi chú thay đổi (để trống sẽ tự nhận diện)" />' +
        '</div>' +
        '<div class="lcs-ver-chips">' +
          VERSION_TAG_PRESETS.map((t) => `<button type="button" class="lcs-ver-chip" data-tag="${t}">#${t}</button>`).join('') +
        '</div>';
      container.parentNode.insertBefore(verForm, container);

      verForm.querySelector('.lcs-ver-tag').addEventListener('input', (e) => {
        ST.versionTag = e.target.value || '';
        syncVersionInputsUI();
      });
      verForm.querySelector('.lcs-ver-note').addEventListener('input', (e) => {
        ST.versionNote = e.target.value || '';
        syncVersionInputsUI();
      });
      verForm.querySelectorAll('.lcs-ver-chip').forEach((chip) => {
        chip.addEventListener('click', () => {
          const val = chip.getAttribute('data-tag') || '';
          ST.versionTag = ST.versionTag.trim().toLowerCase() === val ? '' : val;
          syncVersionInputsUI();
        });
      });

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lcs-nvenc-btn';
      btn.textContent = '⚡ Xuất MP4 Siêu tốc (SEEK2MP4 NVENC)';
      btn.title = 'Xuất MP4 bằng Electron GPU + Direct NVENC trên server cho chế độ hiện tại (JIZURA / Code 3D / Hybrid)';
      btn.addEventListener('click', () => { void runServerNvencRender(); });
      container.insertBefore(btn, container.firstChild);

      const box = document.createElement('div');
      box.className = 'lcs-nvenc-status';
      box.hidden = true;
      box.innerHTML =
        '<div class="lcs-mini-prog"><i></i></div>' +
        '<div class="lcs-status-text"></div>' +
        '<a class="lcs-nvenc-dl" href="#" target="_blank" download hidden>⬇ Tải MP4 NVENC</a>';
      container.parentNode.insertBefore(box, container.nextSibling);

      const hist = document.createElement('div');
      hist.className = 'lcs-ver-history';
      hist.hidden = true;
      box.insertAdjacentElement('afterend', hist);
    });
    renderVersionsPanel();
  }

  async function initBridge() {
    if (ST.booted) return;
    if (!window.J || !window.J.ui || !window.J.ui.renderer || !window.J.uiApi) {
      setTimeout(initBridge, 80);
      return;
    }
    ST.booted = true;
    injectUI();
    installRendererHook();
    bindMutationListeners();

    try {
      const savedMode = sessionStorage.getItem('lcs.visualMode');
      if (savedMode && ['jizura', 'code3d', 'hybrid'].includes(savedMode)) {
        setVisualMode(savedMode);
      }
    } catch {
      // ignore
    }

    const list = await refreshProjectList(false);
    if (list.length > 0 && !sessionStorage.getItem('lcs.bootLoaded')) {
      sessionStorage.setItem('lcs.bootLoaded', '1');
      await loadServerProject(list[0].projectId, true);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => setTimeout(initBridge, 120));
  } else {
    setTimeout(initBridge, 120);
  }
})();
