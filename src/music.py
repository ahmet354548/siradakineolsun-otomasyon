"""Telifsiz fon müziği: her video için kodla, sıfırdan üretilir (hazır şarkı yok).

Sakin pad + arpej + yumuşak bas + hafif ritim. Konuşma sırasında müzik otomatik kısılır.
"""
import os, random, subprocess, wave
import numpy as np

SR = 44100
NOTE = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}
PROGS = {  # (derece, minör mü)
    "major": [[0, 7, 9, 5], [0, 5, 9, 7], [9, 5, 0, 7], [0, 9, 5, 7]],
    "minor": [[9, 5, 0, 7], [9, 7, 5, 7], [9, 0, 5, 7], [9, 5, 7, 0]],
}

def _freq(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)

def _triad(root_pc, base_key, scale_major=True):
    """Anahtar içindeki derece -> akor notaları (MIDI)."""
    root = 48 + (base_key + root_pc) % 12
    # derecenin majör/minör niteliği (majör gamda: I, IV, V majör; ii, iii, vi minör)
    minor_degrees = {2, 4, 9, 11}
    third = 3 if root_pc in minor_degrees else 4
    return [root, root + third, root + 7]

def _env(n, a, r):
    e = np.ones(n, np.float32)
    na, nr = min(int(a * SR), n // 2), min(int(r * SR), n // 2)
    if na: e[:na] = np.linspace(0, 1, na)
    if nr: e[-nr:] = np.linspace(1, 0, nr)
    return e

def generate(duration, seed=0):
    r = random.Random(seed)
    bpm = r.choice([82, 86, 90, 94])
    beat = 60.0 / bpm
    key = r.choice(list(NOTE.values()))
    mode = r.choice(["major", "minor"])
    prog = r.choice(PROGS[mode])
    n = int((duration + 2) * SR)
    out = np.zeros(n, np.float32)
    t_chord = 4 * beat
    t = 0.0; ci = 0
    while t < duration + 2:
        notes = _triad(prog[ci % len(prog)], key)
        i0 = int(t * SR); i1 = min(n, int((t + t_chord) * SR)); m = i1 - i0
        if m <= 0: break
        tt = np.arange(m) / SR
        # pad: hafif detune'lu sinüsler
        pad = np.zeros(m, np.float32)
        for nt in notes:
            f = _freq(nt + 12)
            pad += np.sin(2 * np.pi * f * tt) + 0.6 * np.sin(2 * np.pi * f * 1.003 * tt) + 0.15 * np.sin(2 * np.pi * 2 * f * tt)
        out[i0:i1] += 0.05 * pad * _env(m, 0.9, 0.9)
        # bas: her vuruşta yumuşak kök nota
        for b in range(4):
            j0 = i0 + int(b * beat * SR); j1 = min(n, j0 + int(beat * SR))
            if j0 >= n: break
            k = np.arange(j1 - j0) / SR
            out[j0:j1] += 0.10 * np.sin(2 * np.pi * _freq(notes[0] - 12) * k) * np.exp(-k * 3.5)
        # arpej: sekizlik notalar, kopuk tını
        seq = [notes[0] + 24, notes[1] + 24, notes[2] + 24, notes[1] + 24]
        for s in range(8):
            j0 = i0 + int(s * beat / 2 * SR); j1 = min(n, j0 + int(0.45 * SR))
            if j0 >= n: break
            k = np.arange(j1 - j0) / SR; f = _freq(seq[s % 4])
            out[j0:j1] += 0.035 * (np.sin(2 * np.pi * f * k) + 0.3 * np.sin(2 * np.pi * 2 * f * k)) * np.exp(-k * 7)
        # hafif shaker: ara vuruşlarda filtrelenmiş gürültü
        rng = np.random.default_rng(seed + ci)
        for b in range(4):
            j0 = i0 + int((b + 0.5) * beat * SR); j1 = min(n, j0 + int(0.06 * SR))
            if j0 >= n: break
            k = np.arange(j1 - j0) / SR
            nz = rng.standard_normal(j1 - j0).astype(np.float32)
            nz = np.diff(nz, prepend=0)  # tizleri öne çıkar
            out[j0:j1] += 0.012 * nz * np.exp(-k * 60)
        t += t_chord; ci += 1
    out /= max(1e-6, np.abs(out).max())
    return (out * 0.8 * 32767).astype(np.int16)

def mix(voice_wav, out_wav, seed=0, music_lufs=-30):
    """Sesin altına üretilen müziği ekler; konuşurken müzik kısılır (sidechain)."""
    with wave.open(voice_wav) as wf:
        sr = wf.getframerate(); dur = wf.getnframes() / sr
    raw = voice_wav + ".music_raw.wav"
    with wave.open(raw, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR); wf.writeframes(generate(dur, seed).tobytes())
    mus = voice_wav + ".music.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-af",
                    f"lowpass=f=7000,aecho=0.8:0.6:120|240:0.25|0.15,afade=t=in:d=1.5,afade=t=out:st={max(0, dur - 2):.2f}:d=2,"
                    f"loudnorm=I={music_lufs}:TP=-6", "-t", f"{dur:.2f}", "-ar", str(sr), mus], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", voice_wav, "-i", mus, "-filter_complex",
                    "[1:a][0:a]sidechaincompress=threshold=0.03:ratio=5:attack=30:release=500[duck];"
                    "[0:a][duck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]",
                    "-map", "[a]", "-ar", str(sr), out_wav], check=True)
    return out_wav

if __name__ == "__main__":
    import sys
    d = float(sys.argv[1]) if len(sys.argv) > 1 else 30
    with wave.open("/tmp/muzik_test.wav", "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR); wf.writeframes(generate(d, int(sys.argv[2]) if len(sys.argv) > 2 else 1).tobytes())
    print("/tmp/muzik_test.wav")
