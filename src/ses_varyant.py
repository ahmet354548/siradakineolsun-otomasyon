"""Aynı cümleyi farklı klon ayarlarıyla üretip karşılaştırma için mp3 çıkarır."""
import os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tts import synthesize_clone

CHAIN = ("highpass=f=70,lowpass=f=9500,equalizer=f=250:t=q:w=1:g=-1.5,equalizer=f=7000:t=q:w=1:g=-2,"
         "acompressor=threshold=-22dB:ratio=2:attack=15:release=200,loudnorm=I=-16:TP=-2:LRA=11")
text = sys.argv[1]; out = sys.argv[2]
os.makedirs(out, exist_ok=True)
variants = {
    "1_simdiki_ayar": dict(exaggeration=0.5, cfg_weight=0.4, temperature=0.8, denoise=False),
    "2_sakin_uretim": dict(exaggeration=0.4, cfg_weight=0.5, temperature=0.55, denoise=False),
    "3_sakin_temizleyici": dict(exaggeration=0.4, cfg_weight=0.5, temperature=0.55, denoise=True),
}
for name, kw in variants.items():
    base = f"/tmp/var_{name}"
    wav, dur, _ = synthesize_clone(text, base, **kw)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-af", CHAIN, "-ar", "44100", "-b:a", "160k",
                    os.path.join(out, f"{name}.mp3")], check=True)
    print(name, round(dur, 2), "sn")
