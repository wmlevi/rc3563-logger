import csv
import os
import struct
import threading
import time
import winsound
from datetime import datetime
import requests
import serial

# === НАЛАШТУВАННЯ ===
COM_PORT = "COM3"  # <-- Вкажіть ваш COM-порт із Диспетчера пристроїв (наприклад, COM3, COM4)
BAUD_RATE = 115200
CSV_FILE = "18650_log.csv"
WEBAPP_URL = ""  # <-- Вставте URL /exec (або залиште як є, якщо потрібен тільки CSV/Excel)
STABILIZE_SEC = 1.2  # пауза для стабілізації показань після вставки акумулятора

# === КОНТРОЛЬ ВІДХИЛЕНЬ (ЗА МЕЖАМИ ПАРТІЇ) ===
CHECK_LIMITS = True      # True = вмикати тривожний сигнал при відхиленні, False = вимкнути
MIN_VOLTAGE = 4.12       # Мінімальна допустима напруга, В (партія після заряду: 4.1662–4.1912 В)
MAX_VOLTAGE = 4.21       # Максимальна допустима напруга, В
MIN_RESISTANCE = 22.0    # Мінімальний допустимий опір, мОм (партія після заряду: 23.445–23.996 мОм)
MAX_RESISTANCE = 25.5    # Максимальний допустимий опір, мОм


def read_packet(ser):
    """Читає і розбирає 10-байтний пакет RC3563 із автосинхронізацією."""
    while True:
        pkt = ser.read(10)
        if len(pkt) < 10:
            return None
        status_disp, r_range, r_raw, sign_code, v_range, v_raw = struct.unpack("BB3sBB3s", pkt)
        r_disp_code = (status_disp & 0xF0) >> 4
        v_disp_code = status_disp & 0x0F

        if r_disp_code not in (0x05, 0x06, 0x09, 0x0A) or v_disp_code not in (0x04, 0x08) or sign_code not in (0, 1):
            ser.read(1)  # зсув на 1 байт для синхронізації
            continue

        r_val = struct.unpack("<I", r_raw + b"\x00")[0] / 1e4
        if r_disp_code in (0x06, 0x0A):
            r_mohm = None  # OL (порожній тримач)
        elif r_disp_code == 0x09:
            r_mohm = r_val * 1000.0  # переводимо Ом у мОм
        else:
            r_mohm = r_val  # вже в мОм

        v_val = struct.unpack("<I", v_raw + b"\x00")[0] / 1e4
        if v_disp_code == 0x08:
            voltage = None
        else:
            voltage = v_val * (1.0 if sign_code == 1 else -1.0)

        return voltage, r_mohm


def save_csv(num, ts, v, r_mohm):
    file_exists = os.path.isfile(CSV_FILE)
    with open(CSV_FILE, "a", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        if not file_exists:
            writer.writerow(["№", "Дата/час", "Напруга, В", "Опір, мОм"])
        writer.writerow([num, ts, f"{v:.4f}".replace(".", ","), f"{r_mohm:.3f}".replace(".", ",")])


def send_to_sheets_async(num, ts, v, r_mohm):
    if not WEBAPP_URL.startswith("http"):
        return

    def _worker():
        try:
            resp = requests.post(
                WEBAPP_URL,
                json={"num": num, "time": ts, "voltage": round(v, 4), "resistance": round(r_mohm, 3)},
                timeout=30,
            )
            if resp.status_code == 200 and resp.text.strip() == "OK":
                print(f"   -> [#{num}] Записано в Google Таблицю")
            else:
                print(f"   -> [#{num}] Помилка Google Таблиці (HTTP {resp.status_code})")
        except Exception as e:
            print(f"   -> [#{num}] Помилка відправки в Google Таблицю: {e}")

    threading.Thread(target=_worker, daemon=True).start()


def check_cell_limits(v, r_mohm):
    """Повертає список причин відхилення або порожній список, якщо банка в нормі."""
    reasons = []
    if v < MIN_VOLTAGE:
        reasons.append(f"низька напруга {v:.4f} V (< {MIN_VOLTAGE} V)")
    elif v > MAX_VOLTAGE:
        reasons.append(f"висока напруга {v:.4f} V (> {MAX_VOLTAGE} V)")

    if r_mohm < MIN_RESISTANCE:
        reasons.append(f"низький опір {r_mohm:.3f} mΩ (< {MIN_RESISTANCE} mΩ)")
    elif r_mohm > MAX_RESISTANCE:
        reasons.append(f"високий опір {r_mohm:.3f} mΩ (> {MAX_RESISTANCE} mΩ)")

    return reasons


def play_alarm_beep():
    """Тривожний потрійний сигнал, якщо акумулятор виходить за межі партії."""
    for _ in range(3):
        winsound.Beep(2200, 180)
        time.sleep(0.08)


def main():
    last_num = 0
    if os.path.isfile(CSV_FILE):
        with open(CSV_FILE, "r", encoding="utf-8-sig") as f:
            last_num = max(0, sum(1 for _ in f) - 1)

    hint = f" (у CSV зараз записів: {last_num})" if last_num > 0 else ""
    user_in = input(f"З якого номера почати?{hint} [Enter = з 1]: ").strip()
    cell_num = int(user_in) if user_in.isdigit() else 1

    print(f"Підключення до {COM_PORT}... Починаємо з #{cell_num}. Вставляйте акумулятор 18650 у тримач.")
    if CHECK_LIMITS:
        print(f"Контроль меж: {MIN_VOLTAGE}–{MAX_VOLTAGE} V | {MIN_RESISTANCE}–{MAX_RESISTANCE} mΩ")

    with serial.Serial(COM_PORT, BAUD_RATE, timeout=1) as ser:
        ser.reset_input_buffer()
        waiting_removal = False

        while True:
            res = read_packet(ser)
            if not res:
                continue
            v, r_mohm = res

            if r_mohm is None or v is None or v < 0.5:
                if waiting_removal:
                    print("-> Тримач порожній, готово до наступного 18650.")
                    waiting_removal = False
                continue

            if not waiting_removal:
                time.sleep(STABILIZE_SEC)
                ser.reset_input_buffer()
                res2 = read_packet(ser)
                if not res2 or res2[1] is None or res2[0] is None or res2[0] < 0.5:
                    continue

                v, r_mohm = res2
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_csv(cell_num, ts, v, r_mohm)

                reasons = check_cell_limits(v, r_mohm) if CHECK_LIMITS else []
                if reasons:
                    print(f"[#{cell_num}] {ts} | {v:.4f} V | {r_mohm:.3f} mΩ | !!! УВАГА: {', '.join(reasons)} !!!")
                    play_alarm_beep()
                else:
                    print(f"[#{cell_num}] {ts} | {v:.4f} V | {r_mohm:.3f} mΩ (CSV збережено)")
                    winsound.Beep(1200, 150)

                send_to_sheets_async(cell_num, ts, v, r_mohm)

                cell_num += 1
                waiting_removal = True


if __name__ == "__main__":
    main()