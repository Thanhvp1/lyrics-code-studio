/* ============================================================
   JIZURA — audio: decode, energy envelope, onset, BPM & beat grid
   ============================================================ */
(() => {
'use strict';

/* Pure-DSP multiband + dynamic programming beat & energy analysis (no AI, no network).
   Splits PCM into sub/kick (<170 Hz), mid/snare (170..1800 Hz) and hi-hat/transient (>1800 Hz),
   estimates tempo via harmonic-comb autocorrelation, and tracks beat instants with Ellis (2007) DP. */
J.trackBeatsFromPCM = (mono, sr, duration) => {
  const len = mono.length, targetRate = 100, hop = Math.max(1, Math.round(sr / targetRate));
  const rate = sr / hop, n = Math.floor(len / hop);
  if (n < 16) {
    return { bpm: 120, beats: J.beatGrid(120, 0, duration), energy: new Float32Array(Math.max(1, n)), energyRate: rate };
  }
  const energy = new Float32Array(n), eLow = new Float32Array(n), eMid = new Float32Array(n), eHigh = new Float32Array(n);
  const aLow = 1 - Math.exp(-2 * Math.PI * 170 / sr);
  const aHigh = Math.exp(-2 * Math.PI * 1800 / sr);
  let lp = 0, hp = 0, prevX = 0;
  for (let f = 0; f < n; f++) {
    let sAll = 0, sL = 0, sM = 0, sH = 0;
    const i0 = f * hop, i1 = Math.min(len, i0 + hop), cnt = Math.max(1, i1 - i0);
    for (let i = i0; i < i1; i++) {
      const x = mono[i];
      sAll += x * x;
      lp += aLow * (x - lp);
      hp = aHigh * (hp + x - prevX);
      prevX = x;
      const mid = x - lp - hp;
      sL += lp * lp; sM += mid * mid; sH += hp * hp;
    }
    energy[f] = Math.sqrt(sAll / cnt);
    eLow[f] = Math.sqrt(sL / cnt);
    eMid[f] = Math.sqrt(sM / cnt);
    eHigh[f] = Math.sqrt(sH / cnt);
  }
  const pct = (arr, q) => {
    const s = Array.from(arr).sort((a, b) => a - b);
    return s[Math.min(s.length - 1, Math.floor(s.length * q))] || 0;
  };
  const bandNovelty = (band) => {
    const lg = new Float32Array(n), nov = new Float32Array(n);
    for (let f = 0; f < n; f++) lg[f] = Math.log(1e-5 + band[f]);
    for (let f = 1; f < n; f++) {
      const d1 = Math.max(0, lg[f] - lg[f - 1]);
      let m = 0, k = 0;
      for (let j = Math.max(0, f - 8); j < f; j++) { m += lg[j]; k++; }
      const dLoc = Math.max(0, lg[f] - m / Math.max(1, k));
      nov[f] = d1 + 0.45 * dLoc;
    }
    const sc = pct(nov, 0.95) || pct(nov, 0.99) || 1;
    for (let f = 0; f < n; f++) nov[f] /= sc;
    return nov;
  };
  const nL = bandNovelty(eLow), nM = bandNovelty(eMid), nH = bandNovelty(eHigh);
  const raw = new Float32Array(n), onset = new Float32Array(n);
  for (let f = 0; f < n; f++) raw[f] = 1.35 * nL[f] + 1.0 * nM[f] + 0.75 * nH[f];
  for (let f = 0; f < n; f++) {
    const a = f > 0 ? raw[f - 1] : raw[f], b = raw[f], c = f + 1 < n ? raw[f + 1] : raw[f];
    onset[f] = 0.25 * a + 0.5 * b + 0.25 * c;
  }
  let oMax = 0;
  for (let f = 0; f < n; f++) if (onset[f] > oMax) oMax = onset[f];
  const osc = pct(onset, 0.95) || oMax || 1;
  let oSum = 0;
  for (let f = 0; f < n; f++) { onset[f] = Math.min(2.5, onset[f] / osc); oSum += onset[f]; }
  const oMean = oSum / n;

  // Tempo via harmonic-comb autocorrelation (68..185 BPM)
  const acOn = new Float32Array(n);
  for (let f = 0; f < n; f++) acOn[f] = Math.max(0, onset[f] - oMean * 0.5);
  const minLag = Math.max(4, Math.round(rate * 60 / 185)), maxLag = Math.min(n - 2, Math.round(rate * 60 / 68));
  const minAcf = Math.max(2, Math.floor(minLag / 2)), maxAcf = Math.min(n - 2, maxLag * 3 + 2);
  const acf = new Float32Array(maxAcf + 1);
  for (let lag = minAcf; lag <= maxAcf; lag++) {
    let s = 0;
    for (let f = lag; f < n; f++) s += acOn[f] * acOn[f - lag];
    acf[lag] = s / Math.max(1, n - lag);
  }
  const atAcf = l => (l >= minAcf && l <= maxAcf ? acf[l] : 0);
  const scores = new Float64Array(maxLag + 2);
  let best = -1, bestLag = Math.round(rate * 0.5);
  for (let lag = minLag; lag <= maxLag; lag++) {
    const comb = atAcf(lag) + 0.5 * atAcf(lag * 2) + 0.25 * atAcf(lag * 3) + 0.18 * atAcf(Math.round(lag * 0.5));
    const bpm0 = 60 * rate / lag;
    const w = Math.exp(-0.5 * Math.pow(Math.log2(bpm0 / 124) / 0.65, 2));
    const s = comb * w;
    scores[lag] = s;
    if (s > best) { best = s; bestLag = lag; }
  }
  let lagF = bestLag;
  if (bestLag > minLag && bestLag < maxLag) {
    const a = scores[bestLag - 1], b = scores[bestLag], c = scores[bestLag + 1];
    const d = a - 2 * b + c;
    if (d < -1e-12) lagF = bestLag + J.clamp(0.5 * (a - c) / d, -0.5, 0.5);
  }
  const period = lagF / rate;

  // Fallback phase grid (used for silent/tonal signals or to extrapolate intro/outro)
  let bestPh = 0, bestPS = -1;
  for (let ph = 0; ph < lagF; ph += 0.5) {
    let s = 0;
    for (let t = ph; t < n; t += lagF) s += onset[Math.min(n - 1, Math.round(t))] || 0;
    if (s > bestPS) { bestPS = s; bestPh = ph; }
  }

  let beats = [];
  if (best <= 1e-6 || oSum < 1e-3) {
    for (let t = bestPh / rate; t < duration; t += period) beats.push(+t.toFixed(4));
  } else {
    // Ellis (2007) Dynamic Programming beat tracking
    const pMin = Math.max(8, Math.round(lagF * 0.58)), pMax = Math.max(pMin + 2, Math.round(lagF * 1.75));
    const alpha = 32, pen = new Float32Array(pMax + 1);
    for (let p = pMin; p <= pMax; p++) { const lg = Math.log(p / lagF); pen[p] = alpha * lg * lg; }
    const dp = new Float64Array(n), back = new Int32Array(n).fill(-1);
    for (let f = 0; f < n; f++) {
      let bestPrev = 0, bestB = -1;
      const hiP = Math.min(pMax, f);
      for (let p = pMin; p <= hiP; p++) {
        const cand = dp[f - p] - pen[p];
        if (cand > bestPrev) { bestPrev = cand; bestB = f - p; }
      }
      dp[f] = onset[f] + bestPrev;
      back[f] = bestB;
    }
    let lastAct = n - 1;
    while (lastAct > 0 && onset[lastAct] < 0.08) lastAct--;
    const search0 = Math.max(0, lastAct - Math.round(lagF * 1.2)), search1 = Math.min(n - 1, lastAct + Math.round(lagF * 0.4));
    let endF = search1, bestEnd = -1;
    for (let f = search0; f <= search1; f++) if (dp[f] > bestEnd) { bestEnd = dp[f]; endF = f; }
    const frames = [];
    for (let f = endF; f >= 0; f = back[f]) frames.push(f);
    frames.reverse();
    // Sub-frame peak refinement (±1 frame parabolic / centroid around local onset peak)
    const times = frames.map(f => {
      if (f > 0 && f + 1 < n) {
        const a = onset[f - 1], b = onset[f], c = onset[f + 1];
        if (b >= a && b >= c) {
          const d = a - 2 * b + c;
          if (d < -1e-9) return (f + J.clamp(0.5 * (a - c) / d, -0.45, 0.45)) / rate;
        }
      }
      return f / rate;
    });
    if (times.length < 2) {
      for (let t = bestPh / rate; t < duration; t += period) beats.push(+t.toFixed(4));
    } else {
      // Fill quiet intro, any multi-beat breakdown gaps, and outro so the beat grid is continuous
      const pHead = J.clamp(times[1] - times[0], period * 0.8, period * 1.25);
      const intro = [];
      for (let t = times[0] - pHead; t >= -1e-4; t -= pHead) intro.push(Math.max(0, t));
      intro.reverse();
      const full = intro.slice();
      for (let i = 0; i < times.length; i++) {
        if (i > 0) {
          const gap = times[i] - times[i - 1];
          const steps = Math.round(gap / period);
          if (steps >= 2 && gap > period * 1.65) {
            for (let k = 1; k < steps; k++) full.push(times[i - 1] + gap * k / steps);
          }
        }
        full.push(times[i]);
      }
      const pTail = J.clamp(times[times.length - 1] - times[times.length - 2], period * 0.8, period * 1.25);
      for (let t = full[full.length - 1] + pTail; t < duration; t += pTail) full.push(t);
      beats = full.filter((t, i) => t >= 0 && t < duration + 1e-4 && (i === 0 || t - full[i - 1] > 0.08)).map(t => +t.toFixed(4));
    }
  }

  // Normalised energy (0..1, 95th percentile)
  const p95 = pct(energy, 0.95) || 1;
  const energyN = new Float32Array(n);
  for (let f = 0; f < n; f++) energyN[f] = Math.min(1, energy[f] / p95);
  return { bpm: Math.round(60 / period * 10) / 10, beats, energy: energyN, energyRate: rate };
};

J.analyzeAudio = async (file) => {
  const buf = await file.arrayBuffer();
  const AC = window.AudioContext || window.webkitAudioContext;
  const ac = new AC();
  let audioBuffer;
  try { audioBuffer = await ac.decodeAudioData(buf.slice(0)); } finally { try { ac.close(); } catch (e) {} }
  const sr = audioBuffer.sampleRate, len = audioBuffer.length, ch = audioBuffer.numberOfChannels;
  const mono = new Float32Array(len);
  for (let c = 0; c < ch; c++) { const d = audioBuffer.getChannelData(c); for (let i = 0; i < len; i++) mono[i] += d[i] / ch; }
  const tracked = J.trackBeatsFromPCM(mono, sr, audioBuffer.duration);
  // waveform peaks for the timeline
  const bins = 1600, peaks = new Float32Array(bins), per = Math.max(1, Math.floor(len / bins));
  for (let b = 0; b < bins; b++) { let m = 0; for (let i = b * per, e = Math.min(len, (b + 1) * per); i < e; i += 4) { const v = Math.abs(mono[i]); if (v > m) m = v; } peaks[b] = m; }
  return {
    name: file.name, duration: audioBuffer.duration, sampleRate: sr, buffer: audioBuffer,
    bpm: tracked.bpm, beats: tracked.beats, energy: tracked.energy, energyRate: tracked.energyRate, peaks,
  };
};

/* 16-bit PCM WAV of an AudioBuffer, cut / padded to `duration` seconds (the soundtrack next to an MP4 whose
   audio track some players cannot play, or when the browser has no audio encoder) */
J.audioWav = (buffer, duration, offset = 0, fadeOut = 0) => {
  const sr = buffer.sampleRate, chn = Math.min(2, buffer.numberOfChannels);
  const dur = duration > 0 ? duration : buffer.duration;
  const n = Math.max(1, Math.round(dur * sr));
  const fadeSamples = fadeOut > 0 ? Math.min(n, Math.round(fadeOut * sr)) : 0;
  const bytes = n * chn * 2, ab = new ArrayBuffer(44 + bytes), v = new DataView(ab);
  const str = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  str(0, 'RIFF'); v.setUint32(4, 36 + bytes, true); str(8, 'WAVE'); str(12, 'fmt ');
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, chn, true); v.setUint32(24, sr, true);
  v.setUint32(28, sr * chn * 2, true); v.setUint16(32, chn * 2, true); v.setUint16(34, 16, true); str(36, 'data'); v.setUint32(40, bytes, true);
  const ch = []; for (let c = 0; c < chn; c++) ch.push(buffer.getChannelData(c));
  const L = buffer.length, i0 = Math.max(0, Math.round(offset * sr)); let o = 44;
  for (let i = 0; i < n; i++) {
    const fg = fadeSamples > 0 && (n - 1 - i) < fadeSamples ? Math.max(0, (n - 1 - i) / fadeSamples) : 1;
    for (let c = 0; c < chn; c++) {
      const j = i + i0, x = (j < L ? Math.max(-1, Math.min(1, ch[c][j])) : 0) * fg;
      v.setInt16(o, x < 0 ? x * 0x8000 : x * 0x7fff, true); o += 2;
    }
  }
  return new Blob([ab], { type: 'audio/wav' });
};

/* the last song, kept in this browser (IndexedDB) so a reload does not silently drop the audio from exports */
const IDB = { db: null };
IDB.open = () => IDB.db || (IDB.db = new Promise((res, rej) => {
  if (typeof indexedDB === 'undefined') return rej(new Error('no IndexedDB'));
  const r = indexedDB.open('jizura', 1);
  r.onupgradeneeded = () => { r.result.createObjectStore('files'); };
  r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error);
}));
J.saveSong = async (file) => {
  try {
    const db = await IDB.open(), data = await file.arrayBuffer();
    await new Promise((res, rej) => { const tx = db.transaction('files', 'readwrite'); tx.objectStore('files').put({ name: file.name, type: file.type, data }, 'song'); tx.oncomplete = res; tx.onerror = () => rej(tx.error); });
    return true;
  } catch (e) { return false; }
};
J.loadSong = async () => {
  try {
    const db = await IDB.open();
    const rec = await new Promise((res, rej) => { const tx = db.transaction('files', 'readonly'); const q = tx.objectStore('files').get('song'); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); });
    if (!rec || !rec.data) return null;
    return new File([rec.data], rec.name || 'song', { type: rec.type || '' });
  } catch (e) { return null; }
};
J.saveFontData = async (key, data) => {
  try { const db = await IDB.open(); await new Promise((res, rej) => { const tx = db.transaction('files', 'readwrite'); tx.objectStore('files').put({ data }, 'font:' + key); tx.oncomplete = res; tx.onerror = () => rej(tx.error); }); return true; } catch (e) { return false; }
};
J.loadFontData = async (key) => {
  try { const db = await IDB.open(); const rec = await new Promise((res, rej) => { const tx = db.transaction('files', 'readonly'); const q = tx.objectStore('files').get('font:' + key); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); }); return rec && rec.data ? rec.data : null; } catch (e) { return null; }
};
J.forgetSong = async () => {
  try { const db = await IDB.open(); await new Promise(res => { const tx = db.transaction('files', 'readwrite'); tx.objectStore('files').delete('song'); tx.oncomplete = res; tx.onerror = res; }); } catch (e) {}
};

/* rebuild a beat grid from a user BPM + first-beat offset */
J.beatGrid = (bpm, offset, duration) => {
  const out = []; if (!(bpm > 0)) return out;
  const p = 60 / bpm;
  for (let t = offset; t < duration + 0.01; t += p) if (t >= 0) out.push(+t.toFixed(4));
  return out;
};

/* detect intro end, outro start, and mid-song low-energy gaps for auto-sync */
J.detectSilences = (energy, energyRate, duration, minGap = 2.0) => {
  const rate = energyRate || 50, n = energy ? energy.length : 0;
  const dur = duration > 0 ? duration : (n / rate);
  if (!n || dur <= 0) return { introEnd: Math.min(0.4, dur * 0.1), outroStart: Math.max(0.5, dur - 0.5), gaps: [] };
  const half = Math.max(1, Math.round(rate * 0.175));
  const sm = new Float32Array(n);
  for (let f = 0; f < n; f++) {
    let s = 0, c = 0;
    for (let j = Math.max(0, f - half); j <= Math.min(n - 1, f + half); j++) { s += energy[j]; c++; }
    sm[f] = s / c;
  }
  const sorted = Array.from(sm).sort((a, b) => a - b);
  const p20 = sorted[Math.floor(sorted.length * 0.20)] || 0.05;
  const p80 = sorted[Math.floor(sorted.length * 0.80)] || 0.5;
  const thr = Math.max(0.08, Math.min(0.28, p20 + 0.18 * (p80 - p20)));
  const minActive = Math.max(1, Math.round(rate * 0.3));
  let introF = 0, run = 0;
  for (let f = 0; f < n; f++) {
    run = sm[f] >= thr ? run + 1 : 0;
    if (run >= minActive) { introF = f - minActive + 1; break; }
  }
  let outroF = n - 1; run = 0;
  for (let f = n - 1; f >= 0; f--) {
    run = sm[f] >= thr ? run + 1 : 0;
    if (run >= minActive) { outroF = f + minActive - 1; break; }
  }
  const introEnd = Math.max(0, Math.min(Math.min(dur * 0.35, 25), introF / rate));
  const outroStart = Math.max(Math.min(dur, introEnd + 1), Math.max(dur * 0.65, outroF / rate));
  const gaps = [];
  let g0 = -1;
  const i0 = Math.floor(introEnd * rate), i1 = Math.min(n - 1, Math.ceil(outroStart * rate));
  for (let f = i0; f <= i1; f++) {
    if (sm[f] < thr) { if (g0 < 0) g0 = f; }
    else if (g0 >= 0) {
      const s = g0 / rate, e = f / rate;
      if (e - s >= minGap) gaps.push({ start: +s.toFixed(3), end: +e.toFixed(3), dur: +(e - s).toFixed(3) });
      g0 = -1;
    }
  }
  if (g0 >= 0) {
    const s = g0 / rate, e = i1 / rate;
    if (e - s >= minGap) gaps.push({ start: +s.toFixed(3), end: +e.toFixed(3), dur: +(e - s).toFixed(3) });
  }
  return { introEnd: +introEnd.toFixed(3), outroStart: +outroStart.toFixed(3), gaps };
};

/* auto-distribute line start times across active audio energy and beat grid */
J.autoTimingFromAudio = (lines, audio, timing = {}) => {
  if (!lines || !lines.length || !audio || !(audio.duration > 0)) {
    return { lineTimes: {}, offset: timing.offset ?? 0.4, gaps: 0 };
  }
  const dur = audio.duration;
  const sil = audio.silences || J.detectSilences(audio.energy || [], audio.energyRate || 50, dur);
  const beats = Array.isArray(audio.beats) ? audio.beats : [];
  const snapOn = timing.snap !== false && beats.length > 0;
  const snapBeat = (t) => {
    if (!snapOn) return t;
    let lo = 0, hi = beats.length - 1;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (beats[mid] < t) lo = mid + 1; else hi = mid; }
    let best = t, bd = 0.28;
    for (const k of [lo - 1, lo]) {
      if (k >= 0 && k < beats.length) {
        const d = Math.abs(beats[k] - t);
        if (d < bd) { bd = d; best = beats[k]; }
      }
    }
    return best;
  };
  const energy = audio.energy || [], erate = audio.energyRate || 50;
  const nudgeEnergy = (t, win = 0.25) => {
    if (!energy.length) return t;
    const f0 = Math.max(1, Math.floor((t - win) * erate));
    const f1 = Math.min(energy.length - 1, Math.ceil((t + win) * erate));
    let bestF = -1, bestJump = 0.04;
    for (let f = f0; f <= f1; f++) {
      const prev = (energy[f - 1] + (energy[f - 2] ?? energy[f - 1])) * 0.5;
      const jump = energy[f] - prev;
      if (jump > bestJump) { bestJump = jump; bestF = f; }
    }
    return bestF >= 0 ? bestF / erate : t;
  };
  const tStart = Math.max(0.1, sil.introEnd || 0.4);
  const tEnd = Math.max(tStart + 1, sil.outroStart || (dur - 0.5));
  const scale = timing.lineScale || 1;
  const w = lines.map((L) => {
    if (L.interlude) return L.secs > 0 ? L.secs : 4.0;
    const n = [...(L.text || '')].length;
    return Math.max(1.2, 0.8 + n * 0.17) * scale + (L.gapBefore ? 0.8 : 0);
  });
  const lineTimes = {};
  const anchors = lines.map(L => (L.lrc != null && isFinite(L.lrc)) ? Math.max(0, L.lrc) : null);
  let i = 0;
  while (i < lines.length) {
    if (anchors[i] != null) { lineTimes[i] = +anchors[i].toFixed(3); i++; continue; }
    let j = i;
    while (j < lines.length && anchors[j] == null) j++;
    const segStart = i > 0 ? (lineTimes[i - 1] + Math.max(0.6, w[i - 1] * 0.6)) : tStart;
    const segEnd = j < lines.length ? Math.max(segStart + 0.5 * (j - i), anchors[j] - 0.35) : tEnd;
    const span = Math.max(0.5 * (j - i), segEnd - segStart);
    const gaps = (sil.gaps || []).filter(g => g.dur >= 2.2 && g.start > segStart + 0.5 && g.end < segEnd - 0.5);
    let totW = 0; for (let k = i; k < j; k++) totW += w[k];
    const gapTotal = gaps.reduce((s, g) => s + Math.min(g.dur, span * 0.4), 0);
    const activeSpan = Math.max(0.4 * (j - i), span - gapTotal);
    let accW = 0, usedGaps = 0, gapOffset = 0;
    for (let k = i; k < j; k++) {
      const baseT = segStart + (totW > 0 ? (accW / totW) * activeSpan : 0);
      while (usedGaps < gaps.length && baseT + gapOffset >= gaps[usedGaps].start) {
        gapOffset += Math.min(gaps[usedGaps].dur, span * 0.4);
        usedGaps++;
      }
      let rawT = baseT + gapOffset;
      if (k > i) rawT = snapBeat(nudgeEnergy(rawT));
      else rawT = snapBeat(rawT);
      const prev = k > 0 ? lineTimes[k - 1] : -Infinity;
      const minT = k > 0 ? prev + 0.35 : 0;
      const maxT = j < lines.length ? Math.max(minT, anchors[j] - 0.35 * (j - k)) : Math.max(minT, dur - 0.35 * (j - k));
      const clamped = Math.max(minT, Math.min(maxT, rawT));
      lineTimes[k] = +clamped.toFixed(3);
      accW += w[k];
    }
    i = j;
  }
  return { lineTimes, offset: +(lineTimes[0] ?? tStart).toFixed(2), gaps: (sil.gaps || []).length };
};
})();
