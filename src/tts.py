"""Seslendirme: edge-tts (ücretsiz Microsoft Türkçe sesleri) + kelime zamanlamaları.

Her metin için bir .wav dosyası ve kelime başlangıç zamanları döner.
--dry modunda internet kullanmadan sessiz ses ve tahmini zamanlama üretir (test için).
"""
import asyncio, json, os, re, shutil, subprocess, wave

def _norm(w):
    return re.sub(r"[^0-9a-zçğıöşü]", "", w.lower().replace("İ", "i").replace("I", "ı"))

def _probe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", path], capture_output=True, text=True).stdout
    return float(out.strip())

def _to_wav(src, dst, sr=44100):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", str(sr), dst], check=True)

def _align(display_words, tts_words, total):
    """Ekranda gösterilecek kelimelere (noktalamalı) TTS zamanlarını eşle."""
    starts = [None] * len(display_words)
    k = 0
    for j, dw in enumerate(display_words):
        nd = _norm(dw)
        for kk in range(k, min(k + 4, len(tts_words))):
            nt = _norm(tts_words[kk][1])
            if nt and nd and (nd.startswith(nt) or nt.startswith(nd)):
                starts[j] = tts_words[kk][0]; k = kk + 1; break
    # eşleşmeyenleri komşulardan doğrusal doldur
    known = [(i, s) for i, s in enumerate(starts) if s is not None]
    if not known:
        return _estimate(display_words, total)
    for i in range(len(starts)):
        if starts[i] is None:
            prev = max([p for p in known if p[0] < i], default=(-1, 0.0), key=lambda p: p[0])
            nxt = min([p for p in known if p[0] > i], default=(len(starts), total), key=lambda p: p[0])
            frac = (i - prev[0]) / (nxt[0] - prev[0])
            starts[i] = prev[1] + (nxt[1] - prev[1]) * frac
    return starts

def _estimate(display_words, total):
    lens = [len(w) + 1 for w in display_words]
    s, acc, tot = [], 0, sum(lens)
    for l in lens:
        s.append(total * 0.97 * acc / tot); acc += l
    return s

async def _synth(text, voice, rate, mp3):
    import edge_tts
    try:
        comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    except TypeError:
        comm = edge_tts.Communicate(text, voice, rate=rate)
    words = []
    with open(mp3, "wb") as f:
        async for ch in comm.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                words.append((ch["offset"] / 1e7, ch["text"]))
    return words

# ---------------------------------------------------------------- kendi sesin (klon)
_CLONE = {}
def _clone_model():
    if "m" not in _CLONE:
        import torch
        torch.set_num_threads(os.cpu_count() or 4)
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        try:
            _CLONE["m"] = ChatterboxMultilingualTTS.from_pretrained(device="cpu", t3_model="v3")
        except TypeError:
            _CLONE["m"] = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    return _CLONE["m"]

def _ref_path():
    """Şifreli ses örneğini çöz (VOICE_KEY gizli anahtarı ile)."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = "/tmp/voice_ref.wav"
    if not os.path.exists(out):
        subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000",
                        "-in", os.path.join(root, "secrets", "voice_ref.wav.enc"), "-out", out,
                        "-pass", "env:VOICE_KEY"], check=True)
    return out

_ASR = {}
def _asr():
    if "m" not in _ASR:
        from faster_whisper import WhisperModel
        _ASR["m"] = WhisperModel(os.environ.get("ASR_MODEL", "small"), device="cpu", compute_type="int8")
    return _ASR["m"]

def _letters(t):
    t = t.replace("İ", "i").replace("I", "ı").lower()
    return "".join(ch for ch in t if ch.isalpha())

def verify(text, wav):
    """Üretilen sesi yazıya döküp metinle benzerliğini (0-1) döndürür."""
    import difflib
    try:
        segs, _ = _asr().transcribe(wav, language="tr", beam_size=1, vad_filter=False)
        segs = list(segs)
        heard = " ".join(sg.text for sg in segs)
        lp = min([sg.avg_logprob for sg in segs], default=0.0)
    except Exception as e:
        print("  ASR hata:", e); return 1.0, "", 0.0
    a, b = _letters(text), _letters(heard)
    if not a: return 1.0, heard, lp
    return difflib.SequenceMatcher(None, a, b).ratio(), heard, lp

def roughness(wav):
    """Pürüz ölçüsü: sesli kısımlarda 5 kHz üstü enerji oranı (dB) ve ani sıçramalar."""
    import numpy as np
    with wave.open(wav) as wf:
        sr = wf.getframerate(); x = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    fr = int(0.03 * sr)
    if len(x) < fr * 4: return -99.0, 0.0
    F = x[: len(x) // fr * fr].reshape(-1, fr)
    e = (F ** 2).mean(1); voiced = e > np.percentile(e, 50)
    S = np.abs(np.fft.rfft(F * np.hanning(fr), axis=1)) ** 2; f = np.fft.rfftfreq(fr, 1 / sr)
    hf = 10 * np.log10(S[voiced][:, f > 5000].sum(1) / (S[voiced].sum(1) + 1e-12) + 1e-12)
    jumps = float((np.abs(np.diff(x)) > 0.25).mean() * 1000)
    return float(np.percentile(hf, 90)), jumps

def synthesize_clone(text, out_base, speed=1.0, sr=44100, exaggeration=None, cfg_weight=None, temperature=None, denoise=None):
    import torchaudio as ta
    cfg = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config.json"), encoding="utf-8")).get("clone", {})
    exaggeration = cfg.get("exaggeration", 0.5) if exaggeration is None else exaggeration
    cfg_weight = cfg.get("cfg_weight", 0.4) if cfg_weight is None else cfg_weight
    temperature = cfg.get("temperature", 0.8) if temperature is None else temperature
    denoise = cfg.get("denoise", False) if denoise is None else denoise
    m = _clone_model()
    def _gen(temp):
        try:
            return m.generate(text, language_id="tr", audio_prompt_path=_ref_path(),
                              exaggeration=exaggeration, cfg_weight=cfg_weight, temperature=temp)
        except TypeError:
            return m.generate(text, language_id="tr", audio_prompt_path=_ref_path(),
                              exaggeration=exaggeration, cfg_weight=cfg_weight)
    raw = out_base + "_raw.wav"; wav = out_base + ".wav"
    af = ""
    rnn = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "rnnoise", "sh.rnnn")
    if denoise and os.path.exists(rnn):
        af += f"aresample=48000,arnndn=m={rnn}:mix=0.85,"
    af += ("adeclick=w=55:o=75,"
          "silenceremove=start_periods=1:start_threshold=-45dB,"
          "silenceremove=stop_periods=-1:stop_duration=0.2:stop_threshold=-42dB:stop_silence=0.14,"
          "areverse,silenceremove=start_periods=1:start_threshold=-45dB,areverse")
    if abs(speed - 1.0) > 0.01: af += f",atempo={speed}"
    check = cfg.get("verify", True); thr = cfg.get("verify_threshold", 0.78)
    best = None
    for attempt, temp in enumerate([temperature, max(0.3, temperature - 0.15), temperature + 0.1][: (3 if check else 1)]):
        w = _gen(temp)
        ta.save(raw, w, m.sr)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-af", af, "-ac", "1", "-ar", str(sr), wav], check=True)
        if not check:
            best = (1.0, None); break
        score, heard, lp = verify(text, wav)
        hf90, jumps = roughness(wav) if cfg.get("strict", False) else (-99.0, 0.0)
        if cfg.get("strict", False) and "base_hf" not in _CLONE:
            _CLONE["base_hf"] = roughness(_ref_path())[0]  # kendi kaydının tiz seviyesi = temiz referans
            print(f"  referans tiz90: {_CLONE['base_hf']:.1f} dB")
        hf_lim = _CLONE.get("base_hf", -36.0) + cfg.get("hf_margin_db", 8.0)
        rough = cfg.get("strict", False) and (lp < cfg.get("min_logprob", -0.55) or hf90 > hf_lim or jumps > cfg.get("max_jumps", 0.3))
        total = score - (0.15 if rough else 0.0)
        print(f"  kontrol {attempt + 1}: benzerlik {score:.2f} güven {lp:.2f} tiz90 {hf90:.1f}dB sıçrama {jumps:.2f} {'PÜRÜZLÜ' if rough else 'temiz'} | {heard[:60]}")
        if best is None or total > best[0]:
            best = (total, attempt); shutil.copy(wav, wav + ".best")
        if score >= thr and not rough: break
    if check:
        shutil.copy(wav + ".best", wav)
        if best[0] < thr - 0.15 and not cfg.get("strict", False) or best[0] < thr - 0.2:  # klon başaramadı: bu cümleyi temiz Microsoft sesiyle oku
            print("  klon başarısız, yedek sese geçiliyor")
            return synthesize(text, out_base + "_ms", voice=cfg.get("fallback_voice", "tr-TR-AhmetNeural"), rate="+8%", sr=sr)
    dur = _probe_duration(wav)
    display = text.split()
    return wav, dur, list(zip(display, _estimate(display, dur)))

def synthesize(text, out_base, voice="tr-TR-AhmetNeural", rate="+10%", dry=False, sr=44100):
    """text -> (wav_yolu, süre_sn, [(kelime, başlangıç_sn), ...])"""
    display = text.split()
    wav = out_base + ".wav"
    if voice == "clone" and not dry:
        spd = 1.0
        return synthesize_clone(text, out_base, speed=spd, sr=sr)
    if dry:
        dur = max(1.2, len(text) / 14.0)
        with wave.open(wav, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
            w.writeframes(b"\x00\x00" * int(dur * sr))
        return wav, dur, list(zip(display, _estimate(display, dur)))
    mp3 = out_base + ".mp3"
    tts_words = None
    for attempt in range(3):
        try:
            tts_words = asyncio.run(_synth(text, voice, rate, mp3)); break
        except Exception as e:  # ağ hatası olursa tekrar dene
            print("TTS hata, tekrar:", e)
    if tts_words is None:
        raise RuntimeError("Seslendirme üretilemedi")
    _to_wav(mp3, wav + ".full.wav", sr)
    # baştaki/sondaki sessizliği kes; kelime zamanlarını baştaki kesim kadar kaydır
    with wave.open(wav + ".full.wav") as wf:
        pcm = __import__("numpy").frombuffer(wf.readframes(wf.getnframes()), dtype=__import__("numpy").int16)
    np = __import__("numpy")
    thr = 10 ** (-42 / 20) * 32768
    loud = np.where(np.abs(pcm.astype(np.int32)) > thr)[0]
    a = max(0, loud[0] - int(0.04 * sr)) if len(loud) else 0
    b = min(len(pcm), loud[-1] + int(0.08 * sr)) if len(loud) else len(pcm)
    with wave.open(wav, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes(pcm[a:b].tobytes())
    lead = a / sr
    dur = (b - a) / sr
    tts_words = [(max(0.0, t - lead), w) for t, w in (tts_words or [])]
    starts = _align(display, tts_words, dur) if tts_words else _estimate(display, dur)
    return wav, dur, list(zip(display, starts))

if __name__ == "__main__":
    import sys
    voice = "clone" if "--clone" in sys.argv else "tr-TR-AhmetNeural"
    out = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else "/tmp/tts_test"
    t0 = __import__("time").time()
    r = synthesize(sys.argv[1], out, voice=voice, rate="+0%", dry="--dry" in sys.argv)
    print("süre:", round(r[1], 2), "sn, üretim:", round(__import__("time").time() - t0, 1), "sn ->", r[0])
