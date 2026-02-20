import socket
import mss
import numpy as np
import cv2
import time
import math
import struct
import threading
import pydirectinput

# --- CONFIGURACION ---
TARGET_IP = "127.0.0.1"
VIDEO_PORT = 8080
DATA_PORT = 8081

# SENSIBILIDAD - para no mirar a 10 lados diferentes

SENSITIVITY_X = 10.0
SENSITIVITY_Y = 10.0

pydirectinput.FAILSAFE = False
pydirectinput.PAUSE = 0  # Quitar pausas de la libreria para ir como los de f1

running = True
last_yaw = 0
last_pitch = 0
first_packet = True


def quaternion_to_euler(x, y, z, w):
    t0 = +2.0 * (w * x + y * z)
    t1 = +1.0 - 2.0 * (x * x + y * y)
    pitch_x = math.atan2(t0, t1)

    t2 = +2.0 * (w * y - z * x)
    t2 = +1.0 if t2 > +1.0 else t2
    t2 = -1.0 if t2 < -1.0 else t2
    yaw_y = math.asin(t2)
    return pitch_x, yaw_y


def fix_wrap_around(current, last):
    delta = current - last
    if delta > math.pi:
        delta -= 2 * math.pi
    elif delta < -math.pi:
        delta += 2 * math.pi
    return delta


def listen_gyro_and_move_mouse():
    global last_yaw, last_pitch, first_packet

    sock_data = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock_data.bind(("0.0.0.0", DATA_PORT))
    sock_data.setblocking(False)

    print(f"🚀 MODO TIEMPO REAL: Sincronización 1:1 con Unity.")

    while running:
        try:

            last_data = None
            while True:
                try:
                    data, _ = sock_data.recvfrom(1024)
                    last_data = data
                except BlockingIOError:
                    break

            if last_data is None:
                time.sleep(0.001)
                continue

            text = last_data.decode('utf-8')
            vals = text.split(',')

            if len(vals) == 4:
                q_x, q_y, q_z, q_w = float(vals[0]), float(vals[1]), float(vals[2]), float(vals[3])
                pitch, yaw = quaternion_to_euler(q_x, q_y, q_z, q_w)

                if first_packet:
                    last_yaw = yaw
                    last_pitch = pitch
                    first_packet = False
                    continue

                delta_yaw = fix_wrap_around(yaw, last_yaw)
                delta_pitch = pitch - last_pitch

                last_yaw = yaw
                last_pitch = pitch

                move_x = int(delta_yaw * 100 * SENSITIVITY_X)
                move_y = int(delta_pitch * 100 * SENSITIVITY_Y)

                # Solo enviamos si el movimiento es lógico (evita saltos de carga)
                if abs(move_x) < 500 and abs(move_y) < 500:
                    if move_x != 0 or move_y != 0:
                        pydirectinput.moveRel(-move_x, move_y, relative=True)

        except Exception:
            pass

        time.sleep(0.002)


# --- VIDEO ---
if __name__ == "__main__":
    rx_thread = threading.Thread(target=listen_gyro_and_move_mouse)
    rx_thread.start()

    sock_video = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sct = mss.mss()
    monitor = sct.monitors[1]

    frame_id = 0
    MAX_UDP_SIZE = 60000

    print(f"🎥 Streaming video...")

    try:
        while running:
            img_raw = sct.grab(monitor)
            frame = cv2.cvtColor(np.array(img_raw), cv2.COLOR_BGRA2BGR)
            frame = cv2.resize(frame, (1280, 720))
            _, buffer = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
            data = buffer.tobytes()

            total_size = len(data)
            num_packets = math.ceil(total_size / MAX_UDP_SIZE)

            for i in range(num_packets):
                start = i * MAX_UDP_SIZE
                end = min((i + 1) * MAX_UDP_SIZE, total_size)
                chunk = data[start:end]
                header = struct.pack('BBB', frame_id % 255, i, num_packets)
                sock_video.sendto(header + chunk, (TARGET_IP, VIDEO_PORT))

            frame_id += 1
            time.sleep(0.016)

    except KeyboardInterrupt:
        running = False
        rx_thread.join()