# Sentinel AI: ESP32-CAM Güvenlik Kamerası

ESP32-CAM'den gelen canlı görüntüde **hareket** ve **yüz** algılayan, alarm anında fotoğraf çekip **e-posta ile bildirim** gönderen düşük maliyetli bir güvenlik kamerası.

## Özellikler

- **Hareket algılama:** Art arda gelen kareler karşılaştırılır. Hareket belirlenen süreden uzun sürerse alarm verilir.
- **Yüz algılama ve tanıma:** Yüzler MediaPipe ile bulunur, face_recognition ile kayıtlı kişilerle karşılaştırılır. Tanıdık yüzler yeşil, bilinmeyenler kırmızı çerçeveyle gösterilir.
- **E-posta bildirimi:** Alarm fotoğrafı ek olarak Gmail üzerinden gönderilir.
- **Otomatik Wi-Fi geçişi:** ESP32-CAM kendi ağını yayınlar. Bilgisayar e-posta göndermek için kısa süreliğine internetli ağa geçer, sonra kameraya geri döner.
- **Masaüstü arayüzü:** Canlı görüntü, FPS ve durum bilgisi gösterilir. Tek tuşla yeni tanıdık kişi eklenebilir.
- **Renk düzeltme:** ESP32-CAM görüntüsündeki sarımsı ton giderilir.

## Nasıl çalışır?

```
┌──────────────────────┐   Wi-Fi: "ESP32CAM"    ┌──────────────────────────────┐
│ ESP32-CAM            │  MJPEG yayını :81      │ Bilgisayar (sentinel.py)     │
│ (erişim noktası +    │ ─────────────────────► │  1. Renk düzeltme            │
│  kamera sunucusu)    │                        │  2. Hareket analizi          │
└──────────────────────┘                        │  3. Yüz algılama / tanıma    │
                                                └──────────────┬───────────────┘
                                                               │ alarm
                                                               ▼
                               fotoğrafı kaydet → internetli Wi-Fi'ye geç
                               → Gmail ile gönder → ESP32CAM ağına geri dön
```

E-posta gönderilirken (yaklaşık 20 saniye) kamera bağlantısı kesilir ve arayüzde "İŞLEM YAPILIYOR..." yazar.

## Gerekenler

**Donanım**
- ESP32-CAM (AI Thinker, OV2640 kameralı)
- USB-TTL dönüştürücü (FTDI) ya da ESP32-CAM-MB programlama kartı
- 5V güç kaynağı
- Wi-Fi kartı olan bir Windows bilgisayar

**Yazılım**
- Arduino IDE ve ESP32 kart paketi (Espressif)
- Python 3.9–3.12
- E-posta göndermek için 2 adımlı doğrulaması açık bir Gmail hesabı

## Kurulum

### 1. ESP32-CAM'e kodu yükleme

1. Arduino IDE'de `esp32/esp32camAP/esp32camAP.ino` dosyasını açın.
2. `password` satırına kendi erişim noktası şifrenizi yazın (en az 8 karakter):
   ```cpp
   const char* password = "SIFRENIZ_123";
   ```
3. Araçlar menüsünden şu ayarları seçin:
   - Kart: **AI Thinker ESP32-CAM**
   - Partition Scheme: **Huge APP (3MB No OTA)** ya da en az 3 MB APP alanı olan başka bir seçenek
4. GPIO0'ı GND'ye bağlayıp kodu yükleyin. Yükleme bitince bağlantıyı çıkarıp kartı resetleyin.
5. Seri Monitörü (115200 baud) açın ve yazan yayın adresini not alın.

### 2. Python uygulaması

```powershell
cd python
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

> `face_recognition` paketi `dlib` gerektirir. Windows'ta kurulum hata verirse önce [CMake](https://cmake.org/download/) ve Visual Studio C++ Build Tools kurun.

### 3. `.env` dosyası

`python/.env` dosyasını açıp kendi bilgilerinizi girin:

| Değişken | Açıklama |
|---|---|
| `ESP_STREAM_URL` | Kameranın yayın adresi, örneğin `http://192.168.4.1:81/stream` |
| `ESP_SSID` | ESP32-CAM'in yayınladığı Wi-Fi ağının adı |
| `INTERNET_SSID` | E-posta gönderirken bağlanılacak internetli Wi-Fi ağı |
| `SENDER_EMAIL` | Gönderici Gmail adresi |
| `SENDER_PASSWORD` | Gmail **uygulama şifresi** ([buradan](https://myaccount.google.com/apppasswords) oluşturulur, normal şifre çalışmaz) |
| `RECEIVER_EMAIL` | Bildirimlerin gideceği adres |

Her iki Wi-Fi ağına da bilgisayardan **en az bir kez elle bağlanmış olmanız** gerekir. Uygulama ağ değiştirirken Windows'a kayıtlı profilleri kullanır.

`.env` dosyası `.gitignore`'a eklidir, GitHub'a yüklenmez.

## Kullanım

1. Bilgisayarı `ESP32CAM` Wi-Fi ağına bağlayın.
2. Uygulamayı başlatın:
   ```powershell
   python sentinel.py
   ```
3. Arayüzdeki butonlar:

| Buton | İşlev |
|---|---|
| **BAŞLAT** | Kamera yayınını ve algılamayı başlatır |
| **DURDUR** | Yayını durdurur |
| **E-POSTA** | Alarm e-postalarını açar veya kapatır (varsayılan: kapalı) |
| **KİŞİ EKLE** | O anki kareyi girilen isimle tanıdık yüzlere kaydeder |

**Tanıdık kişi eklemek:** Yüzünüz kameradayken **KİŞİ EKLE**'ye basın ya da `python/tanidik_yuzler/` klasörüne `ISIM.jpg` adıyla net bir yüz fotoğrafı koyun. Dosya adı ekranda isim olarak gösterilir.

**Alarm fotoğrafları** `python/guvenlik_kayitlari/` klasörüne kaydedilir.

## Ayarlar

`sentinel.py` dosyasının başındaki **AYARLAR** bölümünden değiştirilebilir:

| Ayar | Varsayılan | Açıklama |
|---|---|---|
| `MOTION_HASSASIYET` | 15 | Hareket sayılması için değişmesi gereken piksel sayısı. Düşük değer daha hassas demektir. |
| `ALARM_SURESI` | 1 sn | Alarm için hareketin sürmesi gereken süre |
| `GRACE_PERIOD` | 0.6 sn | Hareket bu süreden kısa kesilirse sayaç sıfırlanmaz |
| `TANI_SIKLIGI` | 20 | Yüz tanıma her kaç karede bir yapılır |
| `TANIMA_TOLERANSI` | 0.5 | Yüz eşleştirme eşiği. Düşük değer daha katı eşleşme demektir. |
| `HAREKET_MAIL_ARALIGI` | 10 sn | İki hareket alarmı arasındaki en kısa süre |
| `TANIDIK_MAIL_ARALIGI` | 60 sn | İki tanıdık yüz bildirimi arasındaki en kısa süre |
| `WIFI_BEKLEME_INTERNET` / `WIFI_BEKLEME_ESP` | 12 / 8 sn | Ağ değiştikten sonra bağlantının oturması için beklenen süre |
| `YELLOW_FIX` | True | Sarı ton düzeltmesi açık mı |

## Sorun giderme

| Sorun | Çözüm |
|---|---|
| BAŞLAT'a basınca görüntü gelmiyor | Bilgisayarın `ESP32CAM` ağına bağlı olduğundan emin olun. Seri Monitörde yazan IP adresini `.env` içindeki `ESP_STREAM_URL`'e yazın. Adresi tarayıcıda açıp yayının geldiğini kontrol edin. |
| E-posta gelmiyor | Konsoldaki `E-posta gönderilemedi` mesajına bakın. Normal şifre değil, uygulama şifresi kullanmalısınız. Gmail'de spam klasörünü de kontrol edin. |
| Wi-Fi geçişi başarısız | `netsh wlan show profiles` komutuyla iki ağın da kayıtlı olduğunu kontrol edin. Bağlantı yavaşsa `WIFI_BEKLEME_*` sürelerini artırın. |
| Sürekli yanlış alarm | `MOTION_HASSASIYET` ve `ALARM_SURESI` değerlerini artırın. |
| Tanıdık kişi "BILINMEYEN" görünüyor | Daha net ve önden çekilmiş bir fotoğraf ekleyin ya da `TANIMA_TOLERANSI` değerini biraz artırın (örneğin 0.55). |
| `face_recognition` kurulmuyor | CMake ve C++ Build Tools'u kurun ya da hazır derlenmiş bir `dlib` wheel paketi kullanın. |

## Klasör yapısı

```
├── esp32/
│   └── esp32camAP/
│       ├── esp32camAP.ino     # Erişim noktası + kamera başlatma
│       ├── app_httpd.cpp      # Kamera web sunucusu (Espressif örneği)
│       ├── camera_index.h     # Web arayüzü
│       └── camera_pins.h      # Kart pin tanımları
└── python/
    ├── sentinel.py            # Masaüstü uygulaması
    ├── requirements.txt
    └── .env.example           # Ayar şablonu
```

## Notlar

- Wi-Fi geçişi `netsh` komutuyla yapıldığı için uygulama **yalnızca Windows'ta** tam olarak çalışır.
- ESP32 tarafındaki kamera sunucusu Espressif'in `CameraWebServer` örneğine dayanır.
- Yüz fotoğrafları kişisel veridir. `tanidik_yuzler/` ve `guvenlik_kayitlari/` klasörleri `.gitignore`'a eklidir.
