# Sıradaki Ne Olsun — video otomasyonu

Instagram (@siradakineolsun1) ve TikTok (@siradakineolsun) için faydalı bilgi videolarını
otomatik üreten sistem. Tamamen ücretsiz araçlarla çalışır.

## Nasıl çalışır?
1. `content/queue/` klasöründeki sıradaki konu dosyası (JSON) okunur.
2. Metin, ücretsiz Microsoft Türkçe sesiyle (edge-tts) seslendirilir; kelime zamanları alınır.
3. Grafikler, karaoke altyazı ve bilgi kartı kodla çizilir, FFmpeg ile videoya dönüştürülür.
4. Video `output/` klasörüne yazılır; GitHub Actions'ta "Artifacts" olarak indirilebilir.
5. Üretilen konu `content/done/` klasörüne taşınır.

## Elle çalıştırma (GitHub'da)
Actions sekmesi → **Video üret** → **Run workflow**.

## Ayarlar (`config.json`)
- `voice`: `tr-TR-AhmetNeural` (erkek) veya `tr-TR-EmelNeural` (kadın)
- `rate`: konuşma hızı, örn. `+10%`
- `music`: telifsiz müzik dosyasının yolu (örn. `assets/music/ambient.mp3`) ya da `null`

## Yeni konu ekleme
`content/queue/` içine `002-...json` gibi yeni bir dosya ekle. Örnek için
`001-dunyanin-en-yuksek-10-dagi.json` dosyasına bak. Sayıları seslendirme metninde
(`say`) yazıyla yaz ("sekiz bin doksan bir metre"), böylece doğru okunur.

Yazı tipi: Inter (SIL Open Font License).
