import csv
import json
import math
import re
import os
import struct
import threading
import time
import winsound
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
try:
    import requests
    import serial
    from serial.tools import list_ports
except ImportError:
    requests = serial = list_ports = None

# === НАЛАШТУВАННЯ ===
BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "RC3563Logger" / "settings.json"
BAUD_RATE = 115200
DEFAULTS = {
    "com_port": "COM3",
    "csv_file": str(BASE_DIR / "18650_log.csv"),
    "webapp_url": "",
    "google_enabled": False,
    "stabilize_sec": 1.2,
}

USER_GUIDE = """ІНСТРУКЦІЯ: АВТОМАТИЧНИЙ ЗАПИС ЗАМІРІВ RC3563 У EXCEL (CSV) ТА GOOGLE ТАБЛИЦІ
===============================================================================

Скрипт автоматично зчитує напругу (В) та внутрішній опір (мОм) з приладу RC3563
при вставці акумулятора у тримач, чекає 1,2 секунди для стабілізації, подає
звуковий сигнал і записує один чистий рядок у файл 18650_log.csv (відкривається
в Excel) та, за бажанням, одразу в Google Таблицю онлайн.


-------------------------------------------------------------------------------
КРОК 1. НАЛАШТУВАННЯ ПРИЛАДУ RC3563 ТА ПІДКЛЮЧЕННЯ ДО ПК
-------------------------------------------------------------------------------
1. Увімкніть RC3563 коротким натисканням кнопки Enter.
2. Натисніть кнопку з іконкою шестерні (Settings).
3. Стрілкою вправо знайдіть пункт "Serial Port" і переведіть його в "ON"
   (за замовчуванням він вимкнений!).
4. Підключіть прилад до комп'ютера кабелем USB Type-C / Micro-USB
   (обов'язково кабель із передачею даних, а не лише для зарядки).

Важливо:
- 4-провідний тримач уже компенсує опір проводів, тож спеціально обнуляти
  тримач або заходити в калібрування (Cal R / Cal V) без еталона НЕ потрібно.


-------------------------------------------------------------------------------
КРОК 2. ПЕРЕВІРКА COM-ПОРТУ ТА ДРАЙВЕРІВ У WINDOWS
-------------------------------------------------------------------------------
1. Натисніть Win + X та оберіть "Диспетчер пристроїв".
2. Розгорніть розділ "Порти (COM і LPT)".
3. Якщо бачите рядок на кшталт "USB-SERIAL CH340 (COM3)" без жовтого значка —
   драйвер уже встановлено. Запам'ятайте номер порту (наприклад, COM3).
4. Якщо пристрій висить у "Інших пристроях" або з жовтим трикутником:
   - Натисніть правою кнопкою -> Властивості -> Відомості -> ІД обладнання.
   - Якщо бачите VID_1A86 -> чип CH340, скачайте офіційний інсталятор:
     https://www.wch-ic.com/downloads/CH341SER_EXE.html
   - Якщо бачите VID_10C4 -> чип CP2102/CP210x, скачайте драйвер:
     https://www.silabs.com/software-and-tools/usb-to-uart-bridge-vcp-drivers


-------------------------------------------------------------------------------
КРОК 3. НАЛАШТУВАННЯ GOOGLE ТАБЛИЦІ (ПРОПУСТІТЬ, ЯКЩО ПОТРІБЕН ТІЛЬКИ EXCEL)
-------------------------------------------------------------------------------
1. Створіть нову Google Таблицю.
2. У першому рядку (A1:D1) вставте заголовки колонок:
   №	Дата/час	Напруга, В	Опір, мОм
3. У меню таблиці натисніть: Розширення -> Apps Script.
4. Видаліть весь стандартний код, вставте наступний і збережіть (іконка дискети):

function doPost(e) {
  var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
  var data = JSON.parse(e.postData.contents);
  sheet.appendRow([data.num, data.time, Number(data.voltage), Number(data.resistance)]);
  return ContentService.createTextOutput("OK");
}

5. Натисніть синю кнопку "Ввести в дію" (Розгорнути) -> "Нове введення в дію".
6. Біля "Вибрати тип" натисніть шестерню та оберіть "Веб-додаток".
7. У пункті "Виконати від імені" залиште "мене", а в пункті "Хто має доступ"
   обов'язково оберіть "Усі" (інакше скрипт з ПК не зможе записувати дані).
8. Натисніть "Ввести в дію" -> "Надати доступ" -> оберіть свій акаунт Google.
   Перевірте, що це ваш власний скрипт і запитані дозволи відповідають його призначенню.
   URL /exec має доступ до запису в таблицю — не передавайте його стороннім.
9. Скопіюйте отримане посилання веб-додатку (закінчується на /exec).


-------------------------------------------------------------------------------
КРОК 4. ВСТАНОВЛЕННЯ PYTHON ТА ПІДГОТОВКА СКРИПТУ
-------------------------------------------------------------------------------
1. Якщо Python ще не встановлено на ПК:
   - Скачайте з https://www.python.org/downloads/ і при встановленні
     ОБОВ'ЯЗКОВО поставте галочку внизу "Add python.exe to PATH".
   - Або встановіть через PowerShell командою: winget install Python.Python.3.12
   (Після встановлення закрийте старе вікно терміналу і відкрийте нове.)

2. У PowerShell встановіть бібліотеки:
   python -m pip install pyserial requests

3. Запустіть логер:
   python rc3563_logger.py
   У головному меню виберіть «Налаштування». Вкажіть COM-порт, шлях CSV,
   а за потреби — адресу вебзастосунку Google /exec. Налаштування зберігаються
   автоматично у профілі Windows (%LOCALAPPDATA%\\RC3563Logger\\settings.json).
   URL зберігається локально як текст: не публікуйте цей файл.
   Для роботи тільки з CSV залиште Google Таблиці вимкненими.


-------------------------------------------------------------------------------
КРОК 5. ЗАПУСК ТА РОБОТА ЗІ СКРИПТОМ
-------------------------------------------------------------------------------
1. Відкрийте папку зі скриптом rc3563_logger.py.
2. Натисніть Alt + D (або клікніть в адресний рядок папки), введіть powershell
   і натисніть Enter — консоль відкриється прямо в цій папці.
3. Перший раз встановіть необхідні бібліотеки командою:
   python -m pip install pyserial requests
4. Запустіть скрипт:
   python rc3563_logger.py
   У меню виберіть «Почати вимірювання».

5. ОСОБЛИВІ МОМЕНТИ ПІД ЧАС РОБОТИ:
   - Вибір початкового номера: при кожному запуску скрипт показує, скільки
     записів уже є в 18650_log.csv, і питає:
     "З якого номера почати? [Enter = з 1]:"
     * Натисніть Enter — нумерація піде з 1 (зручно для нової партії або якщо
       ви очистили Google Таблицю).
     * Введіть число (наприклад, 22) і натисніть Enter — нумерація продовжиться
       з потрібного номера (зручно після перерви чи вимкнення світла).
   - Алгоритм заміру: вставляєте акумулятор у тримач -> скрипт чекає 1,2 с ->
     пищить (короткий сигнал) -> записує рядок у 18650_log.csv і в Google Таблицю.
     Витягаєте акумулятор -> скрипт бачить порожній тримач і чекає наступний.
   - Про Excel та локальний CSV: файл 18650_log.csv створюється автоматично
     за вибраним шляхом (за замовчуванням поруч зі скриптом) із розділювачем ";" та десятковою комою "," — він
     відкривається в Excel подвійним кліком із правильними числами, а також
     служить резервною копією, якщо зникне інтернет.
   - Нова чиста партія у CSV: якщо хочете почати новий файл 18650_log.csv
     з нуля, виберіть новий шлях CSV у налаштуваннях. Старий файл залишиться недоторканим.
   - Зупинка скрипту: натисніть Ctrl + C у вікні PowerShell. Логер дочекається завершення
     надсилання поточних записів і повернеться до меню. Якщо інтернет недоступний,
     рядки залишаться в CSV; автоматичного повторного надсилання немає.
"""


def valid_url(value):
    try:
        url = urlsplit(value)
        return (url.scheme == "https" and url.netloc == "script.google.com"
                and re.fullmatch(r"/macros/s/[A-Za-z0-9_-]+/exec", url.path)
                and not url.query and not url.fragment)
    except ValueError:
        return False


def validate_settings(config):
    if not isinstance(config, dict):
        raise ValueError("Неправильний формат налаштувань")
    result = DEFAULTS | {k: config[k] for k in DEFAULTS if k in config}
    if not isinstance(result["com_port"], str) or not re.fullmatch(r"COM[1-9][0-9]*", result["com_port"]):
        raise ValueError("Неправильний COM-порт")
    if not isinstance(result["csv_file"], str) or not result["csv_file"].lower().endswith(".csv"):
        raise ValueError("Потрібен шлях до файлу .csv")
    if not isinstance(result["webapp_url"], str) or (result["webapp_url"] and not valid_url(result["webapp_url"])):
        raise ValueError("Неправильна адреса Google Apps Script")
    if type(result["google_enabled"]) is not bool or (result["google_enabled"] and not result["webapp_url"]):
        raise ValueError("Для Google Таблиць потрібна адреса /exec")
    delay = result["stabilize_sec"]
    if type(delay) not in (int, float) or not math.isfinite(delay) or not 0 <= delay <= 30:
        raise ValueError("Пауза має бути від 0 до 30 секунд")
    return result


def load_settings():
    try:
        return validate_settings(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return DEFAULTS.copy()
    except (OSError, ValueError) as exc:
        print("Не вдалося прочитати налаштування. Використовуються стандартні параметри.")
        return DEFAULTS.copy()


def save_settings(config):
    config = validate_settings(config)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(CONFIG_PATH)


def show_settings(config):
    print(f"COM-порт: {config['com_port']}")
    print(f"CSV: {config['csv_file']}")
    print(f"Google Таблиці: {'увімкнено' if config['google_enabled'] else 'вимкнено'}")
    print(f"Адреса Google: {'збережена' if config['webapp_url'] else 'не задана'}")
    print(f"Пауза стабілізації: {config['stabilize_sec']} с")


def settings_menu(config):
    while True:
        print("\n=== НАЛАШТУВАННЯ ===")
        show_settings(config)
        print("1. COM-порт (список доступних портів)")
        print("2. Шлях до CSV")
        print("3. Адреса Google Apps Script")
        print("4. Увімкнути / вимкнути Google Таблиці")
        print("5. Пауза стабілізації")
        print("0. Назад")
        choice = input("Вибір: ").strip()
        if choice == "0":
            return config
        updated = config.copy()
        try:
            if choice == "1":
                if list_ports is not None:
                    ports = list(list_ports.comports())
                    print("\n".join(f"{p.device}: {p.description}" for p in ports) or "COM-портів не знайдено.")
                else:
                    print("Для пошуку портів установіть pyserial.")
                value = input("COM-порт (Enter — без змін): ").strip().upper()
                if not value:
                    continue
                updated["com_port"] = value
            elif choice == "2":
                value = input("Шлях до CSV (Enter — без змін): ").strip().strip('"')
                if not value:
                    continue
                path = Path(os.path.expandvars(value)).expanduser()
                updated["csv_file"] = str((BASE_DIR / path).resolve())
            elif choice == "3":
                value = input("Адреса /exec (Enter — без змін, - — видалити): ").strip()
                if not value:
                    continue
                updated["webapp_url"] = "" if value == "-" else value
                if not updated["webapp_url"]:
                    updated["google_enabled"] = False
                else:
                    updated["google_enabled"] = True
            elif choice == "4":
                updated["google_enabled"] = not config["google_enabled"]
            elif choice == "5":
                value = input("Пауза, секунд (Enter — без змін): ").strip().replace(",", ".")
                if not value:
                    continue
                updated["stabilize_sec"] = float(value)
            else:
                print("Невідомий пункт.")
                continue
            updated = validate_settings(updated)
            save_settings(updated)
        except (OSError, ValueError) as exc:
            print(f"Зміни не збережено: {exc}")
        else:
            config = updated
            print("Налаштування збережено.")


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


def save_csv(config, num, ts, v, r_mohm):
    path = Path(config["csv_file"])
    path.parent.mkdir(parents=True, exist_ok=True)
    file_exists = path.is_file() and path.stat().st_size > 0
    with open(path, "a", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        if not file_exists:
            writer.writerow(["№", "Дата/час", "Напруга, В", "Опір, мОм"])
        writer.writerow([num, ts, f"{v:.4f}".replace(".", ","), f"{r_mohm:.3f}".replace(".", ",")])


def send_to_sheets_async(config, pending, num, ts, v, r_mohm):
    if not config["google_enabled"]:
        return

    def _worker():
        try:
            resp = requests.post(
                config["webapp_url"],
                json={"num": num, "time": ts, "voltage": round(v, 4), "resistance": round(r_mohm, 3)},
                timeout=30,
            )
            if resp.status_code == 200 and resp.text.strip() == "OK":
                print(f"   -> [#{num}] Записано в Google Таблицю")
            else:
                print(f"   -> [#{num}] Помилка Google Таблиці (HTTP {resp.status_code})")
        except Exception as e:
            print(f"   -> [#{num}] Помилка відправки в Google Таблицю ({type(e).__name__}); запис є у CSV.")

    pending[:] = [thread for thread in pending if thread.is_alive()]
    thread = threading.Thread(target=_worker, daemon=False)
    thread.start()
    pending.append(thread)


def run_measurements(config, pending):
    if serial is None:
        print("Встановіть бібліотеки: python -m pip install pyserial requests")
        return
    last_num = 0
    if os.path.isfile(config["csv_file"]):
        with open(config["csv_file"], "r", encoding="utf-8-sig") as f:
            last_num = max(0, sum(1 for _ in f) - 1)

    hint = f" (у CSV зараз записів: {last_num})" if last_num > 0 else ""
    user_in = input(f"З якого номера почати?{hint} [Enter = з 1]: ").strip()
    if user_in and (not user_in.isdecimal() or int(user_in) < 1):
        print("Початковий номер має бути додатним цілим числом.")
        return
    cell_num = int(user_in) if user_in else 1

    print(f"Підключення до {config['com_port']}... Починаємо з #{cell_num}. Вставляйте акумулятор 18650 у тримач. Ctrl+C — повернутися до меню.")
    with serial.Serial(config["com_port"], BAUD_RATE, timeout=1) as ser:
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
                time.sleep(config["stabilize_sec"])
                ser.reset_input_buffer()
                res2 = read_packet(ser)
                if not res2 or res2[1] is None or res2[0] is None or res2[0] < 0.5:
                    continue

                v, r_mohm = res2
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_csv(config, cell_num, ts, v, r_mohm)
                print(f"[#{cell_num}] {ts} | {v:.4f} V | {r_mohm:.3f} mΩ (CSV збережено)")
                try:
                    winsound.Beep(1200, 150)
                except RuntimeError:
                    pass

                send_to_sheets_async(config, pending, cell_num, ts, v, r_mohm)

                cell_num += 1
                waiting_removal = True


def main():
    config = load_settings()
    while True:
        print("\n=== RC3563 LOGGER ===")
        show_settings(config)
        print("\n1. Почати вимірювання")
        print("2. Налаштування")
        print("3. Інструкція користувача")
        print("0. Вихід")
        try:
            choice = input("Вибір: ").strip()
            if choice == "0":
                break
            if choice == "1":
                pending = []
                try:
                    run_measurements(config, pending)
                except KeyboardInterrupt:
                    print("\nВимірювання зупинено.")
                except OSError as exc:
                    print(f"Помилка порту або CSV: {exc}")
                finally:
                    if pending:
                        print("Очікування завершення надсилання у Google Таблиці...")
                    for thread in pending:
                        thread.join()
            elif choice == "2":
                config = settings_menu(config)
            elif choice == "3":
                print(USER_GUIDE)
                input("Enter — повернутися до меню.")
            else:
                print("Невідомий пункт.")
        except (EOFError, KeyboardInterrupt):
            break
    print("Роботу завершено.")


if __name__ == "__main__":
    main()
