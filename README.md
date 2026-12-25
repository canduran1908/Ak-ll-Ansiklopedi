# Ak-ll-Ansiklopedi

Raspberry Pi ile çalışan, görme engelli kullanıcıların bir nesnenin fotoğrafını
çekip sesli olarak tanımasını ve nesne hakkında soru sormasını sağlayan akıllı
ansiklopedi.

## Özellikler

- GPIO 17'ye bağlı düğmeye basarak fotoğraf çekme ve nesneyi Türkçe anlatma.
- GPIO 27'ye bağlı düğmeyi basılı tutarak soru kaydetme ve konuşma bağlamında
  yanıt alma.
- GPIO 17 düğmesini 5 saniye basılı tutarak Raspberry Pi'yi kapatma.
- Yanıtları Türkçe seslendirme.

## Gereksinimler

- Raspberry Pi OS, kamera ve mikrofon/hoparlör.
- `rpicam-still`, `pw-record`, `wpctl` ve (isteğe bağlı ses düzeyi ayarları için)
  `amixer`.
- Google Gemini API anahtarı ve internet bağlantısı.

Python paketlerini yükleyin:

```bash
python3 -m pip install -r requirements.txt
```

Google Gemini API anahtarını ortam değişkeni olarak ayarlayın; anahtarı kaynak
koda eklemeyin:

```bash
export GEMINI_API_KEY="Gemini_API_anahtarınız"
```

`akilli_ansiklopedi.py` içindeki `HOPARLOR_ID` ve `MIKROFON_ID` değerlerini
cihazınızdaki `wpctl status` çıktısına göre düzenleyin. Betiği GPIO erişimi ve
kapatma komutu için gereken yetkilerle çalıştırın:

```bash
python3 akilli_ansiklopedi.py
```

İlk açılışta sabit Türkçe uyarı sesleri internet üzerinden oluşturulup
`/home/smartbook/sabit_sesler` klasörüne kaydedilir.
