import asyncio
import os
import re
import socket
import subprocess
import threading
import time

import edge_tts
import pygame
import RPi.GPIO as GPIO
from google import genai
from google.genai import types


GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
if not GEMINI_API_KEY:
    raise SystemExit("GEMINI_API_KEY ortam değişkenini ayarlayın.")

# Ses cihazı kimliklerini sisteminizdeki `wpctl status` çıktısına göre ayarlayın.
HOPARLOR_ID = "70"
MIKROFON_ID = "46"

# Açılışta hoparlör sesini yükselt ve mikrofon seviyesini sınırla.
subprocess.run(
    f"wpctl set-default {HOPARLOR_ID} 2>/dev/null; "
    f"wpctl set-volume {HOPARLOR_ID} 1.0 2>/dev/null; "
    f"wpctl set-volume {MIKROFON_ID} 0.70 2>/dev/null; "
    f"amixer sset Master 100% 2>/dev/null; "
    f"amixer sset PCM 100% 2>/dev/null",
    shell=True,
)

# GPIO 17: fotoğraf çekme; 5 saniye basılı tutma: kapatma.
# GPIO 27: basılı tut-konuş.
BUTON_PIN = 17
KONUS_BUTON_PIN = 27

GPIO.setwarnings(False)
GPIO.setmode(GPIO.BCM)
GPIO.setup(BUTON_PIN, GPIO.IN, pull_up_down=GPIO.PUD_UP)
GPIO.setup(KONUS_BUTON_PIN, GPIO.IN, pull_up_down=GPIO.PUD_UP)

pygame.mixer.init()
islem_yapiliyor = False

# Yeni fotoğraf çekilince konuşma hafızası sıfırlanır.
sohbet_gecmisi = []

SES_KLASORU = "/home/smartbook/sabit_sesler"
os.makedirs(SES_KLASORU, exist_ok=True)

SABIT_SESLER = {
    "hazir": ("hazir.mp3", "Sistem hazır. Nesneyi göstermek için butona basın."),
    "cekiliyor": ("cekiliyor.mp3", "Fotoğraf çekiliyor."),
    "inceleniyor": ("inceleniyor.mp3", "Nesne algılandı, inceliyorum."),
    "dusunuyorum": ("dusunuyorum.mp3", "Düşünüyorum."),
    "soru_yok": ("soru_yok.mp3", "Önce bir nesne fotoğrafı çekin."),
    "ses_alinamadi": (
        "ses_alinamadi.mp3",
        "Ses kaydedilemedi, lütfen biraz daha uzun basılı tutarak tekrar deneyin.",
    ),
    "kapatiliyor": (
        "kapatiliyor.mp3",
        "Sistem güvenli bir şekilde kapatılıyor, lütfen parmağınızı butondan çekin.",
    ),
    "hata": ("hata.mp3", "Bir hata oluştu, lütfen tekrar deneyin."),
    "kota": (
        "kota.mp3",
        "Günlük yapay zeka kullanım kotası doldu, daha sonra tekrar deneyin.",
    ),
    "yogun": (
        "yogun.mp3",
        "Sunucular şu an çok yoğun, birkaç saniye sonra tekrar basın.",
    ),
    "internet_yok": ("internet_yok.mp3", "İnternet bağlantısı yok."),
}


def internet_var_mi():
    try:
        socket.create_connection(("8.8.8.8", 53), timeout=3)
        return True
    except OSError:
        return False


async def _ses_olustur(metin, dosya_yolu):
    iletisim = edge_tts.Communicate(
        metin, "tr-TR-EmelNeural", rate="+0%", pitch="+0Hz"
    )
    await iletisim.save(dosya_yolu)


def sabit_sesleri_hazirla():
    for dosya_adi, metin in SABIT_SESLER.values():
        tam_yol = os.path.join(SES_KLASORU, dosya_adi)
        if not os.path.exists(tam_yol):
            asyncio.run(_ses_olustur(metin, tam_yol))


def sabit_cal(anahtar, bekle=True):
    tam_yol = os.path.join(SES_KLASORU, SABIT_SESLER[anahtar][0])
    pygame.mixer.music.load(tam_yol)
    pygame.mixer.music.play()
    if bekle:
        while pygame.mixer.music.get_busy():
            time.sleep(0.05)


def paralel_sesli_oku(metin):
    temiz_metin = metin.replace("*", "").replace("#", "").strip()
    cumleler = [
        cumle.strip()
        for cumle in re.split(r"(?<=[.!?])\s+", temiz_metin)
        if cumle.strip()
    ]
    if not cumleler:
        return

    dosya_yollari = [f"/tmp/yanit_parca_{i}.mp3" for i in range(len(cumleler))]
    hazir_bayraklari = [threading.Event() for _ in cumleler]

    def arka_plan_indir(indeks):
        try:
            asyncio.run(_ses_olustur(cumleler[indeks], dosya_yollari[indeks]))
        finally:
            hazir_bayraklari[indeks].set()

    for i in range(len(cumleler)):
        threading.Thread(
            target=arka_plan_indir, args=(i,), daemon=True
        ).start()

    for i in range(len(cumleler)):
        hazir_bayraklari[i].wait()
        while pygame.mixer.music.get_busy():
            time.sleep(0.03)
        pygame.mixer.music.load(dosya_yollari[i])
        pygame.mixer.music.play()

    while pygame.mixer.music.get_busy():
        time.sleep(0.05)


def gemini_sor(icerik_listesi):
    """Hata veya zaman aşımında sonraki modele geçer; çalışan modeli öne alır."""
    son_hata = ""
    for idx, model_adi in enumerate(list(AKTIF_MODELLER)):
        try:
            print(f"Deneniyor: {model_adi}", flush=True)
            cevap = client.models.generate_content(
                model=model_adi,
                contents=icerik_listesi,
                config=(
                    None
                    if "lite" in model_adi
                    else types.GenerateContentConfig(
                        thinking_config=types.ThinkingConfig(thinking_budget=0)
                    )
                ),
            )
            if cevap and cevap.text:
                if idx > 0:
                    AKTIF_MODELLER.remove(model_adi)
                    AKTIF_MODELLER.insert(0, model_adi)
                    print(
                        f"Hızlı model en başa alındı: {AKTIF_MODELLER}", flush=True
                    )
                return cevap.text
        except Exception as model_err:
            son_hata = str(model_err)
            print(f"{model_adi} hatası: {son_hata}", flush=True)
    raise RuntimeError(son_hata or "Modellerden yanıt alınamadı.")


def hata_seslendir(hata):
    hata_str = str(hata).lower()
    print("HATA DETAYI:", repr(hata), flush=True)
    if "429" in hata_str or "quota" in hata_str or "resource_exhausted" in hata_str:
        sabit_cal("kota", bekle=True)
    elif (
        "503" in hata_str
        or "unavailable" in hata_str
        or "timeout" in hata_str
        or "deadline" in hata_str
    ):
        sabit_cal("yogun", bekle=True)
    else:
        sabit_cal("hata", bekle=True)


# Wi-Fi bağlantısı kurulana kadar bekle.
while not internet_var_mi():
    time.sleep(2)

sabit_sesleri_hazirla()

client = genai.Client(
    api_key=GEMINI_API_KEY,
    http_options=types.HttpOptions(timeout=15000),
)


def guncel_modelleri_kesfet(varsayilan_liste):
    yasakli = ("image", "audio", "tts", "embedding", "live", "omni", "custom", "tuning")
    try:
        bulunanlar = []
        for model in client.models.list():
            ad = model.name.replace("models/", "")
            ad_kucuk = ad.lower()
            if "flash" in ad_kucuk and not any(yasak in ad_kucuk for yasak in yasakli):
                bulunanlar.append(ad)
        if bulunanlar:
            bulunanlar.sort(reverse=True)
            birlesik = []
            for model in bulunanlar + varsayilan_liste:
                if model not in birlesik:
                    birlesik.append(model)
            print(f"Otomatik keşfedilen modeller: {birlesik}", flush=True)
            return birlesik
    except Exception as hata:
        print(f"Model keşif uyarısı (varsayılan kullanılıyor): {hata}", flush=True)
    return varsayilan_liste


AKTIF_MODELLER = guncel_modelleri_kesfet(
    [
        "gemini-3.6-flash",
        "gemini-3.7-flash",
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-2.5-flash",
    ]
)

sabit_cal("hazir", bekle=True)

try:
    while True:
        # Fotoğraf çekme ve yeni sohbet başlatma (GPIO 17).
        if not islem_yapiliyor and GPIO.input(BUTON_PIN) == 0:
            basma_baslangic = time.time()
            kapatma_tetiklendi = False

            while GPIO.input(BUTON_PIN) == 0:
                if time.time() - basma_baslangic >= 5.0:
                    kapatma_tetiklendi = True
                    break
                time.sleep(0.05)

            islem_yapiliyor = True

            if kapatma_tetiklendi:
                sabit_cal("kapatiliyor", bekle=True)
                while GPIO.input(BUTON_PIN) == 0:
                    time.sleep(0.1)
                GPIO.cleanup()
                time.sleep(1.5)
                subprocess.run(["sudo", "poweroff"], check=False)
                break

            if not internet_var_mi():
                sabit_cal("internet_yok", bekle=True)
                islem_yapiliyor = False
                time.sleep(1)
                continue

            try:
                sabit_cal("cekiliyor", bekle=True)

                subprocess.run(
                    [
                        "rpicam-still",
                        "-n",
                        "-t",
                        "150",
                        "--width",
                        "512",
                        "--height",
                        "384",
                        "-q",
                        "75",
                        "-o",
                        "/tmp/anlik_nesne.jpg",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=True,
                )

                sabit_cal("inceleniyor", bekle=False)

                with open("/tmp/anlik_nesne.jpg", "rb") as fotoğraf:
                    gorsel_bayt = fotoğraf.read()

                ilk_mesaj = types.Content(
                    role="user",
                    parts=[
                        types.Part.from_bytes(
                            data=gorsel_bayt, mime_type="image/jpeg"
                        ),
                        types.Part.from_text(
                            text="Bu fotoğraftaki ana nesne nedir? Ne işe yaradığını "
                            "2 kısa cümleyle, akıcı bir Türkçe ile anlat."
                        ),
                    ],
                )

                yanit_metni = gemini_sor([ilk_mesaj])
                sohbet_gecmisi = [
                    ilk_mesaj,
                    types.Content(
                        role="model",
                        parts=[types.Part.from_text(text=yanit_metni)],
                    ),
                ]
                paralel_sesli_oku(yanit_metni)

            except Exception as hata:
                hata_seslendir(hata)
            finally:
                while GPIO.input(BUTON_PIN) == 0:
                    time.sleep(0.1)
                islem_yapiliyor = False

        # Bas-konuş: son fotoğraf ve konuşma geçmişi üzerinden sohbet (GPIO 27).
        elif not islem_yapiliyor and GPIO.input(KONUS_BUTON_PIN) == 0:
            islem_yapiliyor = True

            if not sohbet_gecmisi:
                sabit_cal("soru_yok", bekle=True)
                while GPIO.input(KONUS_BUTON_PIN) == 0:
                    time.sleep(0.05)
                islem_yapiliyor = False
                continue

            if not internet_var_mi():
                sabit_cal("internet_yok", bekle=True)
                while GPIO.input(KONUS_BUTON_PIN) == 0:
                    time.sleep(0.05)
                islem_yapiliyor = False
                continue

            ses_dosyasi = "/tmp/kullanici_ses.wav"
            kayit_sureci = None

            try:
                if os.path.exists(ses_dosyasi):
                    os.remove(ses_dosyasi)

                kayit_sureci = subprocess.Popen(
                    [
                        "pw-record",
                        "--target",
                        MIKROFON_ID,
                        "--rate",
                        "16000",
                        "--channels",
                        "1",
                        ses_dosyasi,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                print("Kayıt başladı (GPIO 27)...", flush=True)

                while GPIO.input(KONUS_BUTON_PIN) == 0:
                    time.sleep(0.05)

                kayit_sureci.terminate()
                try:
                    kayit_sureci.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    kayit_sureci.kill()
                    kayit_sureci.wait()
                print("Kayıt durdu, Gemini'ye gönderiliyor...", flush=True)

                if not os.path.exists(ses_dosyasi) or os.path.getsize(ses_dosyasi) < 2000:
                    sabit_cal("ses_alinamadi", bekle=True)
                else:
                    sabit_cal("dusunuyorum", bekle=False)

                    with open(ses_dosyasi, "rb") as ses:
                        ses_bayt = ses.read()

                    yeni_soru = types.Content(
                        role="user",
                        parts=[
                            types.Part.from_bytes(data=ses_bayt, mime_type="audio/wav"),
                            types.Part.from_text(
                                text="Kullanıcının sesli sorusunu dinle. Az önceki "
                                "fotoğraf ve konuşma geçmişimize göre 2-3 kısa "
                                "cümleyle, akıcı bir Türkçe ile cevap ver."
                            ),
                        ],
                    )

                    yanit_metni = gemini_sor(sohbet_gecmisi + [yeni_soru])
                    sohbet_gecmisi.append(yeni_soru)
                    sohbet_gecmisi.append(
                        types.Content(
                            role="model",
                            parts=[types.Part.from_text(text=yanit_metni)],
                        )
                    )
                    paralel_sesli_oku(yanit_metni)

            except Exception as hata:
                if kayit_sureci and kayit_sureci.poll() is None:
                    kayit_sureci.kill()
                    kayit_sureci.wait()
                hata_seslendir(hata)
            finally:
                islem_yapiliyor = False

        time.sleep(0.05)

except KeyboardInterrupt:
    pass
finally:
    GPIO.cleanup()
