"""
Sentinel AI: ESP32-CAM güvenlik kamerası (masaüstü tarafı)

ESP32-CAM'in yayınını okur, görüntüde hareket ve yüz arar.
Alarm durumunda:
    1. Anlık görüntüyü KAYIT_KLASORU'ne kaydeder
    2. Wi-Fi'yi internetli ağa geçirir
    3. Fotoğrafı e-posta ile gönderir
    4. Tekrar ESP32-CAM ağına dönüp yayına devam eder

Gizli bilgiler (.env) için bkz. .env.example
"""

import os
import smtplib
import ssl
import subprocess
import threading
import time
import tkinter as tk
from datetime import datetime
from email.message import EmailMessage
from tkinter import simpledialog

import cv2
import face_recognition
import mediapipe as mp
import numpy as np
from dotenv import load_dotenv
from PIL import Image, ImageTk


# ============================================================
# AYARLAR
# ============================================================

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

# Bağlantı ve e-posta (.env dosyasından)
ESP_STREAM_URL = os.getenv("ESP_STREAM_URL", "http://192.168.4.1:81/stream")
ESP_SSID = os.getenv("ESP_SSID", "ESP32CAM")
INTERNET_SSID = os.getenv("INTERNET_SSID", "")
SENDER_EMAIL = os.getenv("SENDER_EMAIL", "")
SENDER_PASSWORD = os.getenv("SENDER_PASSWORD", "")  # Gmail uygulama şifresi
RECEIVER_EMAIL = os.getenv("RECEIVER_EMAIL", "")

# Klasörler
KAYIT_KLASORU = "guvenlik_kayitlari"   # Alarm fotoğrafları
TANIDIK_KLASORU = "tanidik_yuzler"     # Tanıdık kişilerin yüz fotoğrafları (dosya adı = isim)

# Hareket algılama
MOTION_HASSASIYET = 15     # Değişen piksel sayısı bu değeri geçerse "hareket" sayılır
ALARM_SURESI = 1           # Hareket bu kadar saniye sürerse alarm verilir
GRACE_PERIOD = 0.6         # Kısa kesintilerde hareket sayacı bu kadar saniye sıfırlanmaz

# Yüz tanıma
TANI_SIKLIGI = 20          # Her N karede bir yüz tanıma yapılır (ağır işlem)
TANIMA_TOLERANSI = 0.5     # Düşük değer = daha katı eşleşme

# E-posta aralıkları (saniye)
HAREKET_MAIL_ARALIGI = 10  # İki hareket alarmı arasında en az bu kadar beklenir
TANIDIK_MAIL_ARALIGI = 60  # Tanıdık yüz bildirimi arasında en az bu kadar beklenir

# Wi-Fi geçişinden sonra bağlantının oturması için beklenen süre (saniye)
WIFI_BEKLEME_INTERNET = 12
WIFI_BEKLEME_ESP = 8

# Görüntü
YELLOW_FIX = True          # ESP32-CAM'in sarımsı görüntüsünü düzelt
GORUNTU_BOYUTU = (640, 480)
HAREKET_BOYUTU = (320, 240)
YUZ_BOYUTU = (160, 120)
YUZ_OLCEK = GORUNTU_BOYUTU[0] // YUZ_BOYUTU[0]  # Yüz koordinatlarını ana görüntüye büyütme katsayısı (4)

# Etiketler
BILINMEYEN = "BILINMEYEN"
TANIYOR = "TANIYOR..."

# Arayüz renkleri
COLOR_BG = "#1e1e1e"
COLOR_PANEL = "#252526"
COLOR_DANGER = "#f44336"
COLOR_SUCCESS = "#4caf50"
COLOR_WARN = "#ff9800"
COLOR_INFO = "#2196F3"
COLOR_IDLE = "#aaaaaa"

# OpenCV çizim renkleri (BGR)
YESIL = (0, 255, 0)
KIRMIZI = (0, 0, 255)
SIYAH = (0, 0, 0)
FONT = cv2.FONT_HERSHEY_PLAIN


# ============================================================
# PAYLAŞILAN DURUM
# Kamera thread'i, e-posta thread'i ve arayüz bu nesneyi ortak kullanır.
# ============================================================

class State:
    running = False            # Kamera döngüsü çalışıyor mu
    system_busy = False        # Alarm/e-posta işlemi sürüyor mu (Wi-Fi değişiyor)
    email_enabled = False      # E-posta butonu açık mı
    recognition_busy = False   # Yüz tanıma thread'i çalışıyor mu

    cap = None                 # cv2.VideoCapture
    frame = None               # Arayüzde gösterilecek son kare
    fps = 0
    status_text = "HAZIR"
    status_color = COLOR_IDLE

    prev_gray = None           # Hareket için önceki (gri) kare
    motion_start_time = None   # Süren hareketin başladığı an
    last_email_time = 0

    known_face_encodings = []
    known_face_names = []
    current_face_names = []    # Son tanıma sonucunda bulunan isimler


state = State()

face_detector = mp.solutions.face_detection.FaceDetection(
    model_selection=0, min_detection_confidence=0.6
)


# ============================================================
# YÜZ TANIMA
# ============================================================

def load_known_faces():
    """TANIDIK_KLASORU içindeki fotoğraflardan yüz kodlamalarını yükler."""
    encodings, names = [], []
    for file_name in os.listdir(TANIDIK_KLASORU):
        if not file_name.endswith((".jpg", ".png")):
            continue
        path = os.path.join(TANIDIK_KLASORU, file_name)
        image = np.array(Image.open(path).convert("RGB"))
        found = face_recognition.face_encodings(image)
        if found:
            encodings.append(found[0])
            names.append(os.path.splitext(file_name)[0].upper())

    state.known_face_encodings = encodings
    state.known_face_names = names


def identify_face(encoding):
    """Bir yüz kodlamasını tanıdık yüzlerle karşılaştırıp ismini döndürür."""
    matches = face_recognition.compare_faces(
        state.known_face_encodings, encoding, tolerance=TANIMA_TOLERANSI
    )
    distances = face_recognition.face_distance(state.known_face_encodings, encoding)
    if len(distances) == 0:
        return BILINMEYEN

    best = np.argmin(distances)
    return state.known_face_names[best] if matches[best] else BILINMEYEN


def recognize_faces_in_background(rgb_small_frame, locations):
    """Ayrı thread'de çalışır; bulunan isimleri state.current_face_names'e yazar."""
    try:
        if state.known_face_encodings and locations:
            encodings = face_recognition.face_encodings(rgb_small_frame, locations)
            state.current_face_names = [identify_face(e) for e in encodings]
    except Exception as e:
        print(f"Tanıma hatası: {e}")
    finally:
        state.recognition_busy = False


def detect_faces(rgb_small_frame):
    """MediaPipe ile yüzleri bulur, face_recognition formatında döndürür:
    [(top, right, bottom, left), ...] (küçük kare koordinatlarında)."""
    results = face_detector.process(rgb_small_frame)
    if not results.detections:
        return []

    width, height = YUZ_BOYUTU
    locations = []
    for detection in results.detections:
        box = detection.location_data.relative_bounding_box
        top = int(max(0, box.ymin * height))
        right = int((box.xmin + box.width) * width)
        bottom = int((box.ymin + box.height) * height)
        left = int(max(0, box.xmin * width))
        locations.append((top, right, bottom, left))
    return locations


# ============================================================
# ALARM VE E-POSTA
# ============================================================

def change_wifi(ssid_name):
    """Windows'ta belirtilen kayıtlı Wi-Fi ağına bağlanır ve bağlantının oturmasını bekler."""
    subprocess.run(f'netsh wlan connect name="{ssid_name}"')
    time.sleep(WIFI_BEKLEME_INTERNET if ssid_name == INTERNET_SSID else WIFI_BEKLEME_ESP)


def send_alert_email(image_path, reason):
    """Alarm fotoğrafını e-posta ile gönderir. Başarılıysa True döner."""
    message = EmailMessage()
    message["From"] = SENDER_EMAIL
    message["To"] = RECEIVER_EMAIL
    message["Subject"] = f"GÜVENLİK ALARMI: {reason}"
    message.set_content(
        f"Tespit Nedeni: {reason}\n"
        f"Tarih: {datetime.now().strftime('%d.%m.%Y %H:%M:%S')}"
    )

    try:
        with open(image_path, "rb") as f:
            message.add_attachment(
                f.read(), maintype="image", subtype="jpeg",
                filename=os.path.basename(image_path),
            )
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context()) as smtp:
            smtp.login(SENDER_EMAIL, SENDER_PASSWORD)
            smtp.send_message(message)
        return True
    except Exception as e:
        print(f"E-posta gönderilemedi: {e}")
        return False


def run_alarm(snapshot, reason):
    """Ayrı thread'de çalışır: fotoğrafı kaydet, internete geç, e-posta at, kameraya dön."""
    state.system_busy = True
    state.status_text = "MAIL GÖNDERİLİYOR..."
    state.status_color = COLOR_WARN

    path = os.path.join(KAYIT_KLASORU, f"alarm_{int(time.time())}.jpg")
    cv2.imwrite(path, snapshot)

    if state.cap:
        state.cap.release()
    change_wifi(INTERNET_SSID)
    send_alert_email(path, reason)
    change_wifi(ESP_SSID)
    state.cap = cv2.VideoCapture(ESP_STREAM_URL)

    state.system_busy = False
    state.status_text = "SİSTEM AKTİF"
    state.status_color = COLOR_SUCCESS
    state.motion_start_time = None


def trigger_alarm(image, reason, min_interval):
    """Son e-postadan bu yana min_interval saniye geçtiyse alarmı arka planda başlatır."""
    if not state.email_enabled:
        return
    if time.time() - state.last_email_time <= min_interval:
        return
    state.last_email_time = time.time()
    threading.Thread(target=run_alarm, args=(image.copy(), reason)).start()


# ============================================================
# GÖRÜNTÜ İŞLEME
# ============================================================

def fix_yellow_tint(image):
    """Maviyi artırıp kırmızı ve yeşili azaltarak sarımsı renk tonunu giderir."""
    b, g, r = cv2.split(image)
    b = cv2.add(b, 15)
    g = cv2.subtract(g, 10)
    r = cv2.subtract(r, 10)
    return cv2.merge((b, g, r))


def check_motion(image, last_motion_time):
    """Önceki kareyle karşılaştırıp hareketi işler.
    Hareket varsa ekrana süresini yazar, gerekirse alarm verir.
    Son hareketin zamanını (güncellenmiş haliyle) döndürür."""
    small = cv2.resize(image, HAREKET_BOYUTU)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (21, 21), 0)

    previous = state.prev_gray
    state.prev_gray = gray
    if previous is None:
        return last_motion_time

    delta = cv2.absdiff(previous, gray)
    changed = cv2.threshold(delta, 25, 255, cv2.THRESH_BINARY)[1]
    motion_area = np.sum(changed) / 255

    now = time.time()
    if motion_area > MOTION_HASSASIYET:
        if state.motion_start_time is None:
            state.motion_start_time = now
        duration = now - state.motion_start_time

        cv2.rectangle(image, (10, 10), (220, 50), SIYAH, -1)
        cv2.putText(image, f"HAREKET: {duration:.1f}s", (20, 40), FONT, 1.5, YESIL, 2)

        if duration > ALARM_SURESI:
            trigger_alarm(image, "Hareket Alarmi", HAREKET_MAIL_ARALIGI)
        return now

    # Hareket yok: kısa kesintileri tolere et, uzun sürerse sayacı sıfırla
    if state.motion_start_time is not None and now - last_motion_time > GRACE_PERIOD:
        state.motion_start_time = None
    return last_motion_time


def process_faces(image, frame_count):
    """Yüzleri bulur, ara sıra tanıma başlatır, kutuları çizer, tanıdık yüzde bildirim atar."""
    small_rgb = cv2.cvtColor(cv2.resize(image, YUZ_BOYUTU), cv2.COLOR_BGR2RGB)
    locations = detect_faces(small_rgb)
    if not locations:
        return

    # Tanıma ağır bir işlem: arka planda ve sadece her TANI_SIKLIGI karede bir
    if not state.recognition_busy and frame_count % TANI_SIKLIGI == 0:
        state.recognition_busy = True
        threading.Thread(
            target=recognize_faces_in_background, args=(small_rgb.copy(), locations)
        ).start()

    names = state.current_face_names
    for i, (top, right, bottom, left) in enumerate(locations):
        name = names[i] if i < len(names) else TANIYOR

        if name not in (BILINMEYEN, TANIYOR):
            trigger_alarm(image, f"Tanidik: {name}", TANIDIK_MAIL_ARALIGI)

        s = YUZ_OLCEK
        color = YESIL if name != BILINMEYEN else KIRMIZI
        cv2.rectangle(image, (left * s, top * s), (right * s, bottom * s), color, 2)
        cv2.putText(image, name, (left * s, bottom * s + 30), FONT, 1.2, color, 2)


def capture_loop():
    """Kamera thread'i: kare oku, işle, arayüz için state.frame'e koy."""
    frame_count = 0
    last_motion_time = 0
    last_time = time.time()

    while state.running:
        if state.system_busy:  # E-posta gönderilirken kamera bağlantısı yok
            time.sleep(0.1)
            continue

        try:
            ok, raw = state.cap.read()
            if not ok or raw is None:
                continue

            image = cv2.resize(raw, GORUNTU_BOYUTU)
            if YELLOW_FIX:
                image = fix_yellow_tint(image)

            last_motion_time = check_motion(image, last_motion_time)
            process_faces(image, frame_count)

            state.frame = image.copy()
            frame_count += 1

            now = time.time()
            elapsed = now - last_time
            state.fps = 1 / elapsed if elapsed > 0 else 0
            last_time = now

        except Exception as e:
            print(f"Hata: {e}")
            time.sleep(0.01)


# ============================================================
# ARAYÜZ
# ============================================================

def start_system():
    load_known_faces()
    state.cap = cv2.VideoCapture(ESP_STREAM_URL)
    if state.cap.isOpened():
        state.running = True
        threading.Thread(target=capture_loop, daemon=True).start()
        update_gui()


def stop_system():
    state.running = False
    if state.cap:
        state.cap.release()


def toggle_email():
    state.email_enabled = not state.email_enabled
    if state.email_enabled:
        btn_email.config(text="E-POSTA: AKTİF", bg=COLOR_SUCCESS)
    else:
        btn_email.config(text="E-POSTA: KAPALI", bg=COLOR_DANGER)


def save_new_face():
    """O anki kareyi girilen isimle tanıdık yüzlere ekler."""
    if state.frame is None:
        return
    name = simpledialog.askstring("Kayıt", "İsim:")
    if name:
        cv2.imwrite(os.path.join(TANIDIK_KLASORU, f"{name.upper()}.jpg"), state.frame)
        load_known_faces()


def update_gui():
    """Her 30 ms'de bir son kareyi ve durum bilgisini ekrana basar."""
    if state.frame is not None and not state.system_busy:
        image = Image.fromarray(cv2.cvtColor(state.frame, cv2.COLOR_BGR2RGB))
        image = image.resize((video_label.winfo_width(), video_label.winfo_height()))
        photo = ImageTk.PhotoImage(image)
        video_label.imgtk = photo  # Referansı tut, yoksa resim silinir
        video_label.configure(image=photo)

    if state.system_busy:
        lbl_status.config(text="⚠️ İŞLEM YAPILIYOR...", fg=COLOR_WARN)
    else:
        lbl_status.config(text=state.status_text, fg=state.status_color)
    lbl_fps.config(text=f"FPS: {int(state.fps)}")

    if state.running or state.system_busy:
        root.after(30, update_gui)


def make_button(parent, text, color, command, width):
    button = tk.Button(parent, text=text, bg=color, fg="white", command=command, width=width)
    button.pack(side=tk.LEFT, padx=5)
    return button


if __name__ == "__main__":
    os.makedirs(KAYIT_KLASORU, exist_ok=True)
    os.makedirs(TANIDIK_KLASORU, exist_ok=True)

    root = tk.Tk()
    root.title("Sentinel AI")
    root.geometry("700x550")
    root.configure(bg=COLOR_BG)

    toolbar = tk.Frame(root, bg=COLOR_PANEL, pady=10)
    toolbar.pack(fill=tk.X)

    make_button(toolbar, "BAŞLAT", COLOR_SUCCESS, start_system, 8)
    make_button(toolbar, "DURDUR", COLOR_DANGER, stop_system, 8)
    btn_email = make_button(toolbar, "E-POSTA: KAPALI", COLOR_DANGER, toggle_email, 15)
    make_button(toolbar, "KİŞİ EKLE", COLOR_INFO, save_new_face, 10)

    lbl_status = tk.Label(toolbar, text="HAZIR", bg=COLOR_PANEL, fg=COLOR_IDLE,
                          font=("Arial", 11, "bold"))
    lbl_status.pack(side=tk.LEFT, padx=10)
    lbl_fps = tk.Label(toolbar, text="FPS: 0", bg=COLOR_PANEL, fg=COLOR_IDLE)
    lbl_fps.pack(side=tk.RIGHT, padx=10)

    video_label = tk.Label(root, bg="black")
    video_label.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

    root.mainloop()
