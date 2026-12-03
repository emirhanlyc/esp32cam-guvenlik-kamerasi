# Sentinel AI: ESP32-CAM Güvenlik Kamerası

ESP32-CAM'den gelen canlı görüntüde **hareket** ve **yüz** algılayan, alarm anında fotoğraf çekip **e-posta ile bildirim** gönderen bir güvenlik kamerası projesi.

## Nasıl çalışır?

```
ESP32-CAM (Wi-Fi erişim noktası "ESP32CAM")
        │  MJPEG yayını  http://192.168.4.1:81/stream
        ▼
Bilgisayar (python/sentinel.py)
  ├─ Hareket analizi (OpenCV, kare farkı)
  ├─ Yüz algılama (MediaPipe) + yüz tanıma (face_recognition)
  └─ Alarm:
       1. Anlık görüntüyü guvenlik_kayitlari/ klasörüne kaydeder
       2. Wi-Fi'yi internetli ağa geçirir (netsh)
       3. Fotoğrafı Gmail SMTP ile e-posta olarak gönderir
       4. Tekrar ESP32CAM ağına dönüp yayına devam eder
```

ESP32-CAM kendi Wi-Fi ağını yayınladığı için bilgisayar e-posta göndermek üzere kısa süreliğine internete bağlı ağa geçer ve ardından kameraya geri döner.

## Klasör yapısı

```
esp32/esp32camAP/    ESP32-CAM Arduino kodu (erişim noktası + kamera web sunucusu)
python/sentinel.py   Masaüstü uygulaması (Tkinter arayüzü, algılama, e-posta)
python/.env.example  Ayar şablonu
```

## Kurulum

### 1. ESP32-CAM
1. Arduino IDE'de `esp32/esp32camAP/esp32camAP.ino` dosyasını açın.
2. `password` satırına en az 8 karakterlik kendi erişim noktası şifrenizi yazın.
3. Kart: **AI Thinker ESP32-CAM**. Partition Scheme: en az 3 MB APP alanı olan bir seçenek.
4. Kodu yükleyin.

### 2. Python uygulaması (Windows)
```powershell
cd python
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env   # ardından .env dosyasını kendi bilgilerinizle doldurun
python sentinel.py
```

> `face_recognition` paketi `dlib` gerektirir. Windows'ta kurulum için CMake ve Visual Studio C++ Build Tools gerekebilir.

Gmail ile göndermek için hesabınızda 2 adımlı doğrulamayı açıp bir **uygulama şifresi** oluşturun ve bunu `SENDER_PASSWORD` olarak kullanın.

## Kullanım

| Buton | İşlev |
|---|---|
| BAŞLAT / DURDUR | Kamera yayınını ve algılamayı başlatır/durdurur |
| E-POSTA | Alarm e-postalarını açar/kapatır |
| KİŞİ EKLE | O anki kareyi bir isimle `tanidik_yuzler/` klasörüne kaydeder |

Ayarlanabilir değerler `sentinel.py` içindedir: `MOTION_HASSASIYET`, `ALARM_SURESI` (saniye), `GRACE_PERIOD`, `TANI_SIKLIGI`.
