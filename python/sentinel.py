import cv2
import numpy as np
import threading
import time
import os
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from tkinter import *
from tkinter import simpledialog
from PIL import Image, ImageTk
import mediapipe as mp
import face_recognition
from dotenv import load_dotenv

# --- AYARLAR ---
# Gizli bilgiler koda yazılmaz; .env dosyasından okunur (bkz. .env.example)
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

ESP_STREAM_URL = os.getenv("ESP_STREAM_URL", "http://192.168.4.1:81/stream")
ESP_SSID = os.getenv("ESP_SSID", "ESP32CAM")
INTERNET_SSID = os.getenv("INTERNET_SSID", "")

SENDER_EMAIL = os.getenv("SENDER_EMAIL", "")
SENDER_PASSWORD = os.getenv("SENDER_PASSWORD", "")  # Gmail uygulama şifresi
RECEIVER_EMAIL = os.getenv("RECEIVER_EMAIL", "")

KAYIT_KLASORU = "guvenlik_kayitlari"
TANIDIK_KLASORU = "tanidik_yuzler"
 

COLOR_BG = "#1e1e1e"
COLOR_PANEL = "#252526"
COLOR_DANGER = "#f44336"
COLOR_SUCCESS = "#4caf50"
COLOR_WARN = "#ff9800" 
COLOR_INFO = "#2196F3" 

if not os.path.exists(KAYIT_KLASORU): os.makedirs(KAYIT_KLASORU)
if not os.path.exists(TANIDIK_KLASORU): os.makedirs(TANIDIK_KLASORU)

# Global Değişkenler
recognition_busy = False 
running = False
system_busy = False 
email_enabled = False 
frame = None
fps = 0
status_text = "HAZIR"
status_color = "#aaaaaa"
cap = None 
motion_start_time = None
last_email_time = 0 
prev_frame = None  # Hareket için önceki kare

known_face_encodings = []
known_face_names = []
current_face_names = []

mp_face_detection = mp.solutions.face_detection
face_detection = mp_face_detection.FaceDetection(model_selection=0, min_detection_confidence=0.6)

# --- FONKSİYONLAR ---

def toggle_email():
    global email_enabled
    email_enabled = not email_enabled
    btn_email.config(text="E-POSTA: AKTİF" if email_enabled else "E-POSTA: KAPALI", 
                     bg=COLOR_SUCCESS if email_enabled else COLOR_DANGER)

def hex_to_rgb(hex_color):
    hex_color = hex_color.lstrip('#')
    return tuple(int(hex_color[i:i+2], 16) for i in (2, 0, 4)) 

YELLOW_FIX = True  # Sarı filtreyi düzeltmek için

def background_recognition(rgb_small_frame, locations):
    """Bu fonksiyon artık koordinatları doğru alıyor"""
    global current_face_names, recognition_busy
    try:
        if known_face_encodings and locations:
            # MediaPipe'tan gelen locations zaten (top, right, bottom, left) formatında olmalı
            encodings = face_recognition.face_encodings(rgb_small_frame, locations)
            
            names = []
            for encoding in encodings:
                matches = face_recognition.compare_faces(known_face_encodings, encoding, tolerance=0.5)
                name = "BILINMEYEN"
                
                face_distances = face_recognition.face_distance(known_face_encodings, encoding)
                if len(face_distances) > 0:
                    best_match_index = np.argmin(face_distances)
                    if matches[best_match_index]:
                        name = known_face_names[best_match_index]
                names.append(name)
            current_face_names = names
    except Exception as e:
        print(f"Tanıma Hatası: {e}")
    finally:
        recognition_busy = False

def change_wifi(ssid_name):
    os.system(f'netsh wlan connect name="{ssid_name}"')
    time.sleep(12 if ssid_name == INTERNET_SSID else 8)

def send_alert_email(image_path, reason):
    em = EmailMessage()
    em['From'] = SENDER_EMAIL
    em['To'] = RECEIVER_EMAIL
    em['Subject'] = f"GÜVENLİK ALARMI: {reason}"
    em.set_content(f"Tespit Nedeni: {reason}\nTarih: {datetime.now().strftime('%d.%m.%Y %H:%M:%S')}")
    try:
        with open(image_path, 'rb') as f:
            em.add_attachment(f.read(), maintype='image', subtype='jpeg', filename=os.path.basename(image_path))
        with smtplib.SMTP_SSL('smtp.gmail.com', 465, context=ssl.create_default_context()) as smtp:
            smtp.login(SENDER_EMAIL, SENDER_PASSWORD)
            smtp.sendmail(SENDER_EMAIL, RECEIVER_EMAIL, em.as_string())
        return True
    except: return False

def alarm_sequence_task(snapshot_frame, reason):
    global system_busy, cap, status_text, status_color, motion_start_time
    system_busy = True 
    status_text = "MAIL GÖNDERİLİYOR..."
    status_color = COLOR_WARN
    path = f"{KAYIT_KLASORU}/alarm_{int(time.time())}.jpg"
    cv2.imwrite(path, snapshot_frame)
    if cap: cap.release()
    change_wifi(INTERNET_SSID)
    send_alert_email(path, reason)
    change_wifi(ESP_SSID)
    cap = cv2.VideoCapture(ESP_STREAM_URL)
    system_busy = False 
    status_text = "SİSTEM AKTİF"
    status_color = COLOR_SUCCESS
    motion_start_time = None



# --- AYARLARDA ŞU DEĞİŞİKLİĞİ YAPALIM ---
MOTION_HASSASIYET = 15  
ALARM_SURESI = 1        
GRACE_PERIOD = 0.6      # Takılmalara karşı "hoşgörü" süresi (Saniye)
TANI_SIKLIGI = 20       # Her 20 karede bir yüz analizi yap

def capture_loop():
    global frame, fps, running, cap, current_face_names, recognition_busy
    global motion_start_time, system_busy, last_email_time, prev_frame

    frame_count = 0 
    last_motion_detected_time = 0 
    last_time = time.time()
    
    while running:
        if system_busy: 
            time.sleep(0.1); continue
        
        try:
            ret, raw_img = cap.read()
            if not ret or raw_img is None: continue

            # --- 1. RENK DÜZELTME (Sarılığı Azaltma) ---
            img = cv2.resize(raw_img, (640, 480))
            if YELLOW_FIX:
                # Mavi kanalı %10 artır, Kırmızı ve Yeşili %5 kıs (Sarıyı öldürür)
                b, g, r = cv2.split(img)
                b = cv2.add(b, 15)
                g = cv2.subtract(g, 10)
                r = cv2.subtract(r, 10)
                img = cv2.merge((b, g, r))

            # --- 2. HAREKET ANALİZİ ---
            motion_frame = cv2.resize(img, (320, 240))
            gray = cv2.cvtColor(motion_frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (21, 21), 0)

            if prev_frame is not None:
                delta = cv2.absdiff(prev_frame, gray)
                thresh = cv2.threshold(delta, 25, 255, cv2.THRESH_BINARY)[1]
                motion_area = np.sum(thresh) / 255

                if motion_area > MOTION_HASSASIYET:
                    last_motion_detected_time = time.time()
                    if motion_start_time is None: motion_start_time = time.time()
                    sure = time.time() - motion_start_time
                    cv2.rectangle(img, (10, 10), (220, 50), (0, 0, 0), -1)
                    cv2.putText(img, f"HAREKET: {sure:.1f}s", (20, 40), 1, 1.5, (0, 255, 0), 2)

                    if sure > ALARM_SURESI and email_enabled and (time.time() - last_email_time > 10):
                        last_email_time = time.time()
                        threading.Thread(target=alarm_sequence_task, args=(img.copy(), "Hareket Alarmi")).start()
                else:
                    if motion_start_time is not None and (time.time() - last_motion_detected_time > GRACE_PERIOD):
                        motion_start_time = None
            prev_frame = gray

            # --- 3. YÜZ ALGILAMA VE TANIMA ---
            # Yüz tespiti her karede olsun (çizim için), Tanıma seyrek olsun
            small_rgb = cv2.cvtColor(cv2.resize(img, (160, 120)), cv2.COLOR_BGR2RGB)
            results = face_detection.process(small_rgb)
            
            face_locations = []
            if results.detections:
                h_s, w_s = 120, 160
                for detection in results.detections:
                    bbox = detection.location_data.relative_bounding_box
                    # Mediapipe -> face_recognition formatına çevir (top, right, bottom, left)
                    top = int(max(0, bbox.ymin * h_s))
                    right = int((bbox.xmin + bbox.width) * w_s)
                    bottom = int((bbox.ymin + bbox.height) * h_s)
                    left = int(max(0, bbox.xmin * w_s))
                    face_locations.append((top, right, bottom, left))

                # Arka planda tanıma thread'ini başlat (Sadece TANI_SIKLIGI'nda bir)
                if not recognition_busy and frame_count % TANI_SIKLIGI == 0:
                    recognition_busy = True
                    threading.Thread(target=background_recognition, args=(small_rgb.copy(), face_locations)).start()

                # ÇİZİM VE MAİL KONTROLÜ
                for i, (t, r, b, l) in enumerate(face_locations):
                    name = current_face_names[i] if i < len(current_face_names) else "TANIYOR..."
                    
                    # Mail tetikleyici (Tanıdık ise)
                    if name != "BILINMEYEN" and name != "TANIYOR..." and email_enabled:
                        if time.time() - last_email_time > 60:
                            last_email_time = time.time()
                            threading.Thread(target=alarm_sequence_task, args=(img.copy(), f"Tanidik: {name}")).start()

                    # Koordinatları 640x480'e geri ölçekle (160x120 * 4)
                    color = (0, 255, 0) if name != "BILINMEYEN" else (0, 0, 255)
                    cv2.rectangle(img, (l*4, t*4), (r*4, b*4), color, 2)
                    cv2.putText(img, name, (l*4, b*4 + 30), 1, 1.2, color, 2)

            frame = img.copy()
            frame_count += 1
            fps = 1 / (time.time() - last_time) if (time.time() - last_time) > 0 else 0
            last_time = time.time()

        except Exception as e:
            print(f"Hata: {e}"); time.sleep(0.01)

# --- GUI ---
def start_system():
    global running, cap; load_known_faces()
    cap = cv2.VideoCapture(ESP_STREAM_URL)
    if cap.isOpened():
        running = True
        threading.Thread(target=capture_loop, daemon=True).start()
        update_gui()

def stop_system():
    global running; running = False
    if cap: cap.release()

def load_known_faces():
    global known_face_encodings, known_face_names
    known_face_encodings = []; known_face_names = []
    for f in os.listdir(TANIDIK_KLASORU):
        if f.endswith((".jpg", ".png")):
            img = np.array(Image.open(os.path.join(TANIDIK_KLASORU, f)).convert('RGB'))
            enc = face_recognition.face_encodings(img)
            if enc:
                known_face_encodings.append(enc[0])
                known_face_names.append(os.path.splitext(f)[0].upper())

def save_new_face():
    if frame is not None:
        name = simpledialog.askstring("Kayıt", "İsim:")
        if name: cv2.imwrite(f"{TANIDIK_KLASORU}/{name.upper()}.jpg", frame); load_known_faces()

def update_gui():
    if frame is not None and not system_busy:
        img_pil = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        imgtk = ImageTk.PhotoImage(img_pil.resize((video_label.winfo_width(), video_label.winfo_height())))
        video_label.imgtk = imgtk
        video_label.configure(image=imgtk)
    lbl_status.config(text="⚠️ İŞLEM YAPILIYOR..." if system_busy else status_text, fg=COLOR_WARN if system_busy else status_color)
    lbl_fps.config(text=f"FPS: {int(fps)}")
    if running or system_busy: root.after(30, update_gui)

root = Tk()
root.title("Sentinel AI")
root.geometry("700x550")
root.configure(bg=COLOR_BG)

top = Frame(root, bg=COLOR_PANEL, pady=10)
top.pack(fill=X)

Button(top, text="BAŞLAT", bg=COLOR_SUCCESS, fg="white", command=start_system, width=8).pack(side=LEFT, padx=5)
Button(top, text="DURDUR", bg=COLOR_DANGER, fg="white", command=stop_system, width=8).pack(side=LEFT, padx=5)
btn_email = Button(top, text="E-POSTA: KAPALI", bg=COLOR_DANGER, fg="white", command=toggle_email, width=15)
btn_email.pack(side=LEFT, padx=5)
Button(top, text="KİŞİ EKLE", bg=COLOR_INFO, fg="white", command=save_new_face, width=10).pack(side=LEFT, padx=5)

lbl_status = Label(top, text="HAZIR", bg=COLOR_PANEL, fg="#aaaaaa", font=("Arial", 11, "bold"))
lbl_status.pack(side=LEFT, padx=10)
lbl_fps = Label(top, text="FPS: 0", bg=COLOR_PANEL, fg="#aaaaaa")
lbl_fps.pack(side=RIGHT, padx=10)

video_label = Label(root, bg="black")
video_label.pack(fill=BOTH, expand=True, padx=10, pady=10)

root.mainloop()