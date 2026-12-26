import csv
import json
import math
from pathlib import Path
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
WEBAPP_URL = ""  # Власний URL /exec; порожньо для CSV
STABILIZE_SEC = 1.2  # пауза для стабілізації показань після вставки акумулятора

VERSION = "1.2"
PRESETS_FILE = Path(__file__).resolve().with_name("presets.json")
PRESENCE_THRESHOLD = 0.5
DEFAULT_PRESET = {'name': 'Lishen / TerraE 3000 — після першого заряджання', 'min_voltage': 4.165, 'max_voltage': 4.21, 'min_resistance': 24.0, 'max_resistance': 26.2}


def validate_preset(p):
    if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"].strip():
        raise ValueError("Пресет повинен мати назву.")
    for k in ("min_voltage", "max_voltage", "min_resistance", "max_resistance"):
        x = p.get(k)
        if type(x) not in (float, int) or not math.isfinite(x) or x < 0:
            raise ValueError(f"Некоректне значення {k} у пресеті {p['name']}.")
    if p["min_voltage"] > p["max_voltage"] or p["min_resistance"] > p["max_resistance"]:
        raise ValueError("Мінімальна межа не може бути більшою за максимальну.")
    return p


def save_presets(presets):
    names = set()
    for p in presets:
        validate_preset(p)
        key = p["name"].strip().casefold()
        if key in names:
            raise ValueError("Назви пресетів повинні бути унікальними.")
        names.add(key)
    temporary = PRESETS_FILE.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(presets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(PRESETS_FILE)


def load_presets():
    if not PRESETS_FILE.exists():
        save_presets([DEFAULT_PRESET.copy()])
    presets = json.loads(PRESETS_FILE.read_text(encoding="utf-8-sig"))
    if not isinstance(presets, list):
        raise ValueError("presets.json має містити список пресетів.")
    names = set()
    for p in presets:
        validate_preset(p)
        name = p["name"].strip().casefold()
        if name in names:
            raise ValueError("У presets.json повторюються назви пресетів.")
        names.add(name)
    return presets


def input_preset(old=None):
    old = old or {}
    name = input(f"Назва [{old.get('name', '')}]: ").strip() or old.get("name", "")
    preset = {"name": name}
    for key, label in (
        ("min_voltage", "Мінімальна напруга, В"),
        ("max_voltage", "Максимальна напруга, В"),
        ("min_resistance", "Мінімальний опір, мОм"),
        ("max_resistance", "Максимальний опір, мОм"),
    ):
        while True:
            value = input(f"{label} [{old.get(key, '')}]: ").strip().replace(",", ".")
            try:
                x = float(value) if value else old[key]
                if not math.isfinite(x) or x < 0:
                    raise ValueError
                preset[key] = x
                break
            except (ValueError, KeyError):
                print("Введіть невід’ємне число.")
    return validate_preset(preset)


def choose_preset():
    presets = load_presets()
    while True:
        print(f"\nRC3563 Logger v{VERSION} — вибір пресету")
        for i, p in enumerate(presets, 1):
            print(f"{i}. {p['name']} | {p['min_voltage']:.3f}–{p['max_voltage']:.3f} V | "
                  f"{p['min_resistance']:.1f}–{p['max_resistance']:.1f} mΩ")
        print("N. Створити новий пресет")
        print("E. Редагувати пресет")
        print("0. Без контролю меж (контроль полярності залишається)")
        value = input("Ваш вибір [Enter = 1]: ").strip().casefold()
        if not value and presets:
            return presets[0]
        if value == "0":
            return None
        if value.isdigit() and 1 <= int(value) <= len(presets):
            return presets[int(value)-1]
        try:
            if value in ("n", "н"):
                candidate = presets + [input_preset()]
                save_presets(candidate)
                presets = candidate
            elif value in ("e", "е"):
                idx = int(input("Номер пресету для редагування: ")) - 1
                if idx < 0 or idx >= len(presets):
                    raise ValueError("Невірний номер пресету.")
                candidate = presets.copy()
                candidate[idx] = input_preset(presets[idx])
                save_presets(candidate)
                presets = candidate
            else:
                print("Оберіть номер або команду N/E/0.")
        except (ValueError, OSError) as exc:
            print(f"Пресет не змінено: {exc}")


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


def check_cell_limits(v, r_mohm, preset):
    if preset is None:
        return []
    reasons = []
    lo, hi = preset["min_voltage"], preset["max_voltage"]
    if v < lo:
        reasons.append(f"низька напруга {v:.4f} V (< {lo} V)")
    elif v > hi:
        reasons.append(f"висока напруга {v:.4f} V (> {hi} V)")
    lo, hi = preset["min_resistance"], preset["max_resistance"]
    if r_mohm < lo:
        reasons.append(f"низький опір {r_mohm:.3f} mΩ (< {lo} mΩ)")
    elif r_mohm > hi:
        reasons.append(f"високий опір {r_mohm:.3f} mΩ (> {hi} mΩ)")
    return reasons


def play_polarity_alarm(v, cell_num):
    print(f"!!! ПЕРЕПЛУТАНА ПОЛЯРНІСТЬ [#{cell_num}]: {v:.4f} V. "
          "Вимір не записано — перевстановіть акумулятор правильно.")
    winsound.Beep(1600, 1000)


def play_alarm_beep():
    """Тривожний потрійний сигнал, якщо акумулятор виходить за межі партії."""
    for _ in range(3):
        winsound.Beep(2200, 180)
        time.sleep(0.08)


def main():
    try:
        preset = choose_preset()
    except (OSError, ValueError) as exc:
        print(f"Не вдалося відкрити пресети: {exc}. Перевірте presets.json.")
        return
    last_num = 0
    if os.path.isfile(CSV_FILE):
        with open(CSV_FILE, "r", encoding="utf-8-sig") as f:
            last_num = max(0, sum(1 for _ in f) - 1)

    hint = f" (у CSV зараз записів: {last_num})" if last_num > 0 else ""
    user_in = input(f"З якого номера почати?{hint} [Enter = з 1]: ").strip()
    cell_num = int(user_in) if user_in.isdigit() else 1

    print(f"Підключення до {COM_PORT}... Починаємо з #{cell_num}. Вставляйте акумулятор 18650 у тримач.")
    if preset is not None:
        print(f"Пресет: {preset['name']}")
        print(f"Контроль меж: {preset['min_voltage']:.3f}–{preset['max_voltage']:.3f} V | "
              f"{preset['min_resistance']:.1f}–{preset['max_resistance']:.1f} mΩ")
    else:
        print("Контроль меж вимкнений; контроль полярності активний.")

    with serial.Serial(COM_PORT, BAUD_RATE, timeout=1) as ser:
        ser.reset_input_buffer()
        waiting_removal = False
        reverse_warned = False

        while True:
            res = read_packet(ser)
            if not res:
                continue
            v, r_mohm = res

            if v is not None and v <= -PRESENCE_THRESHOLD:
                if not reverse_warned:
                    play_polarity_alarm(v, cell_num)
                    reverse_warned = True
                # Не вважаємо від’ємну напругу порожнім тримачем.
                continue
            reverse_warned = False

            if r_mohm is None or v is None or v < PRESENCE_THRESHOLD:
                if waiting_removal:
                    print("-> Тримач порожній, готово до наступного 18650.")
                    waiting_removal = False
                continue

            if not waiting_removal:
                time.sleep(STABILIZE_SEC)
                ser.reset_input_buffer()
                res2 = read_packet(ser)
                if not res2:
                    continue
                if res2[0] is not None and res2[0] <= -PRESENCE_THRESHOLD:
                    if not reverse_warned:
                        play_polarity_alarm(res2[0], cell_num)
                        reverse_warned = True
                    continue
                if res2[1] is None or res2[0] is None or res2[0] < PRESENCE_THRESHOLD:
                    continue

                v, r_mohm = res2
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_csv(cell_num, ts, v, r_mohm)

                reasons = check_cell_limits(v, r_mohm, preset)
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