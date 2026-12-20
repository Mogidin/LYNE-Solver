# -*- coding: utf-8 -*-
"""
LYNE — снятие скриншотов всех пазлов (наборы A–Z, пазлы 01–25).

Игра уже запущена. Скрипт работает с открытым окном LYNE (клиентская область 1280x1024).
Координаты элементов получены из скриншотов ref и проверены на живом окне.

Логика:
1. На экране «Наборы» (список контейнеров) динамически находит плашки наборов
   (широкие светлые кнопки), распознаёт их буквы (OCR по бинаризованному кропу).
2. Прокручивает список кликами по полосе прокрутки (x=838), пока не обработает
   все наборы A–Z.
3. Для каждого набора кликает по его плашке -> сетка пазлов.
4. В сетке последовательно открывает каждый пазл (01 выделен слева вверху,
   02–25 сеткой 4x6), делает скриншот клиентской области и сохраняет как "{буква}{номер}.png".
5. Закрывает пазл: клик по закладке (правый верхний угол) -> меню -> «Выход».
6. Возвращается к списку наборов кнопкой возврата.
"""
import os
import sys
import time
from collections import deque

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import numpy as np
import pyautogui
import easyocr
from PIL import Image

import lyne_win as lw

# ---------------------------------------------------------------- конфиг
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SCRIPT_DIR, "screenshots")
os.makedirs(OUT_DIR, exist_ok=True)

# Задержки (сек)
T_CLICK = 0.15      # между действиями мыши
T_SCREEN = 2.2      # пауза после клика по пазу перед скриншотом (ждать конца анимации)
T_TRANSIT = 1.6     # пауза на переход экрана

# Именованные координаты (клиентская область 1280x1024)
SCROLL_X = 838          # x центра полосы прокрутки списка наборов
SCROLL_TOP = 200        # клик у самого верха полосы -> прокрутка к началу
SCROLL_STEP = 100       # шаг прокрутки вниз кликом по полосе
SCROLL_BOTTOM = 800

# Кнопка возврата на экране набора пазлов (низ слева)
BACK_LEVELS = (468, 909)

# Пазл: закладка (правый верхний угол), меню -> "Возобновить"/"Выход"
TAB = (1245, 55)
MENU_RESUME = (639, 511)
MENU_EXIT = (639, 682)

# Сетка пазлов внутри набора
PUZZLE_01 = (469, 113)                  # пазл 01 (отдельная кнопка слева вверху)
PUZZLE_COLX = [469, 582, 696, 810]      # x-центры 4 колонок (02-25)
PUZZLE_ROWS = [227, 340, 454, 568, 682, 796]  # y-центры 6 рядов

# Диапазон кнопок поиска на экране "Наборы"
SETLIST_X0, SETLIST_X1 = 360, 820

# ---------------------------------------------------------------- OCR
_reader = None

def get_reader():
    global _reader
    if _reader is None:
        _reader = easyocr.Reader(["en"], gpu=False, verbose=False)
    return _reader


def ocr_bw(crop_pil, allowlist=None):
    """Распознать текст на PIL-изображении, предварительно бинаризовав и увеличив."""
    g = crop_pil.convert("L")
    bw = g.point(lambda p: 0 if p < 190 else 255)
    bw = bw.resize((bw.width * 4, bw.height * 4), Image.LANCZOS)
    args = dict(detail=0)
    if allowlist:
        args["allowlist"] = allowlist
    r = get_reader()
    try:
        return r.readtext(np.array(bw), **args)
    except Exception:
        return []


def ocr_one_char(pil):
    res = ocr_bw(pil, allowlist="ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    if not res:
        return ""
    # light OCR gives tokens; take first single letter
    for t in res:
        t = t.replace(" ", "")
        if len(t) == 1:
            return t
    return "".join(res) if res else ""


# ---------------------------------------------------------------- вспомогательные
class GameClosed(Exception):
    """Окно игры пропало/закрыто — кадр не 1280x1024."""


def shot_client(name=None):
    img, _, _, _, _ = lw.capture_client(hwnd)
    if img.size != (1280, 1024):
        raise GameClosed(f"Окно игры недоступно (кадр {img.size})")
    if name:
        img.save(os.path.join(OUT_DIR, name))
    return img


# Область сравнения стабильности: исключаем правый верхний угол, где после
# открытия пазла анимируется закладка (иначе diff не затухает).
STABLE_ROI = (0, 0, 1140, 1024)


def _frame_signature(img):
    """Уменьшенная подпись кадра для быстрого сравнения (ROI без закладки)."""
    small = img.crop(STABLE_ROI).convert("L").resize((160, 128), Image.BILINEAR)
    return np.asarray(small, dtype=np.int16)


def wait_stable(timeout=3.5, poll=0.12, settle_needed=2, min_wait=0.5):
    """Ждёт окончания анимации перехода: пока два кадра подряд почти не
    отличаются. Возвращает последний стабильный кадр. Это быстрее фиксированной
    паузы и надёжнее её."""
    t0 = time.time()
    img = shot_client()
    prev = _frame_signature(img)
    stable = 0
    while time.time() - t0 < timeout:
        time.sleep(poll)
        img = shot_client()
        cur = _frame_signature(img)
        diff = float(np.mean(np.abs(cur - prev)))
        if diff < 0.5:
            stable += 1
            if stable >= settle_needed and (time.time() - t0) >= min_wait:
                return img
        else:
            stable = 0
        prev = cur
    return img


def click(cx, cy, wait=0.0):
    pyautogui.click(ox + cx, oy + cy)
    if wait:
        time.sleep(wait)


def find_set_buttons(img, with_letters=True):
    """
    Находит плашки наборов на экране "Наборы".
    Возвращает список dict {x, y, letter, box}.
    """
    w, h = img.size
    px = img.load()
    lights = lambda p: p[0] >= 205 and p[1] >= 205 and p[2] >= 205
    seen = set()
    comps = []
    for y in range(140, 870):
        for x in range(SETLIST_X0, SETLIST_X1):
            if (x, y) in seen or not lights(px[x, y]):
                continue
            q = deque([(x, y)]); seen.add((x, y))
            minx = maxx = x; miny = maxy = y; n = 0
            while q:
                cx, cy = q.popleft(); n += 1
                minx = min(minx, cx); maxx = max(maxx, cx)
                miny = min(miny, cy); maxy = max(maxy, cy)
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        nx, ny = cx + dx, cy + dy
                        if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in seen and lights(px[nx, ny]):
                            seen.add((nx, ny)); q.append((nx, ny))
            bw = maxx - minx; bh = maxy - miny
            if bw >= 260 and bh >= 60:   # широкая плашка набора
                comps.append((minx, miny, maxx, maxy, n))
    buttons = []
    for (minx, miny, maxx, maxy, n) in comps:
        cx = (minx + maxx) // 2
        cy = (miny + maxy) // 2
        letter = ""
        if with_letters:
            letter_crop = img.crop((minx + 40, cy - 45, minx + 130, cy + 45))
            letter = ocr_one_char(letter_crop)
        buttons.append({"x": cx, "y": cy, "letter": letter,
                        "box": (minx, miny, maxx, maxy)})
    # сортируем сверху вниз
    buttons.sort(key=lambda b: b["y"])
    return buttons


def is_levels_list(img):
    """Экран списка наборов «Наборы» — на нём видны широкие плашки."""
    return len(find_set_buttons(img, with_letters=False)) >= 3


def is_set_grid(img):
    """Экран сетки пазлов набора: слева вверху светлая плитка «01»."""
    p = img.getpixel((468, 113))
    return p[0] >= 205 and p[1] >= 205 and p[2] >= 205


def recognize_level_letter(img):
    """Букву набора из шапки сетки пазлов (единственная крупная буква)."""
    crop = img.crop((538, 69, 855, 158))
    return ocr_one_char(crop)


# ---------------------------------------------------------------- пазлы набора
def all_puzzles(letter):
    """Список (номер, позиция) для пазлов набора.
    Пазл 01 пропускается ТОЛЬКО у набора A (там обучающая анимация),
    у остальных наборов снимаем и 01."""
    pos = []
    if letter != "A":
        pos.append((1, PUZZLE_01))
    n = 2
    for row in PUZZLE_ROWS:
        for colx in PUZZLE_COLX:
            pos.append((n, (colx, row)))
            n += 1
    return pos


def _is_saved_puzzle(path):
    """Готовый валидный скриншот пазла (1280x1024, не сетка и не меню)."""
    if not os.path.exists(path):
        return False
    try:
        im = Image.open(path).convert("RGB")
    except Exception:
        return False
    if im.size != (1280, 1024):
        return False
    return (not is_set_grid(im)) and (not is_menu(im))


def process_set(letter):
    """На сетке набора: снять пазлы (для A — 02..25, для остальных — 01..25).
    Уже готовые валидные файлы пропускаются."""
    positions = all_puzzles(letter)
    saved = 0
    for i, (px_, py_) in positions:
        num = f"{i:02d}"
        fname = f"{letter}{num}.png"
        fpath = os.path.join(OUT_DIR, fname)
        if _is_saved_puzzle(fpath):
            continue
        # вход в пазл (с повтором клика, если первый не сработал)
        for attempt in range(4):
            click(px_, py_)
            img = wait_stable()       # дождаться конца анимации перехода к пазлу
            if not is_set_grid(img):
                break
            time.sleep(0.3)
        else:
            print(f"    [!] {letter}{num}: пазл не открылся (осталась сетка)")
        img.save(fpath)
        saved += 1

        # открыть меню: закладка (с повторами)
        for attempt in range(4):
            click(TAB[0], TAB[1])
            m = wait_stable()
            if is_menu(m):
                break
            time.sleep(0.3)
        else:
            print(f"    [!] {letter}{num}: меню не открылось")

        # выйти: кнопка «Выход» (с повторами)
        for attempt in range(4):
            click(MENU_EXIT[0], MENU_EXIT[1])
            g = wait_stable()
            if is_set_grid(g):
                break
            time.sleep(0.3)
        else:
            print(f"    [!] {letter}{num}: не вернулись к сетке набора")

    print(f"  набор {letter}: сохранено {saved} (всего пазлов {len(positions)})")


# ---------------------------------------------------------------- главный цикл
def is_menu(img):
    """Экран меню паузы (кнопки «Возобновить»/«Выход»)."""
    a = img.getpixel((403, 682))
    b = img.getpixel((402, 511))
    return all(v >= 205 for v in a) and all(v >= 205 for v in b)


def normalize_to_levels_list():
    """Приводит игру к экрану списка наборов «Наборы» (из пазла/меню/сетки)."""
    for _ in range(5):
        img = shot_client()
        if is_levels_list(img):
            return True
        if is_set_grid(img):
            click(BACK_LEVELS[0], BACK_LEVELS[1]); wait_stable(); continue
        if is_menu(img):
            click(MENU_EXIT[0], MENU_EXIT[1]); wait_stable(); continue
        # вероятно открытый пазл -> закладка -> меню
        click(TAB[0], TAB[1]); wait_stable()
    return is_levels_list(shot_client())


def page_letters(buttons):
    """Определяет буквы видимых плашек страницы по алфавитной последовательности.
    OCR списка может ошибаться (путает E/F и т.п.), но на странице наборы всегда
    идут подряд по алфавиту. Возвращает список букв ([] если не распознать)."""
    n = len(buttons)
    if n == 0:
        return []
    raw = [b["letter"] for b in buttons]
    best_score, best_k = -1, 0
    for k in range(0, 27 - n):
        score = sum(1 for i, r in enumerate(raw) if r == chr(65 + k + i))
        if score > best_score:
            best_score, best_k = score, k
    if best_score == 0:
        return []                # ни одна буква не распознана — доверять нельзя
    return [chr(65 + best_k + i) for i in range(n)]


def scroll_to_top(max_steps=15):
    """Надёжно прокручивает список наборов к самому началу: кликает по полосе
    вверх, пока сверху не окажется набор «A» или пока экран не перестанет
    меняться два шага подряд."""
    try:
        lw.activate(hwnd)
    except Exception:
        pass
    if not normalize_to_levels_list():
        return False
    prev_sig = None
    nochange = 0
    for _ in range(max_steps):
        img = shot_client()
        if not is_levels_list(img):
            normalize_to_levels_list()
            continue
        bs = find_set_buttons(img, with_letters=True)
        letters = page_letters(bs)
        if letters and letters[0] == "A":
            return True
        cur_sig = _frame_signature(img)
        if prev_sig is not None and float(np.mean(np.abs(cur_sig - prev_sig))) < 0.2:
            nochange += 1
            if nochange >= 2:
                return True      # вверх больше не листается — считаем, что вверху
        else:
            nochange = 0
        prev_sig = cur_sig
        pyautogui.click(ox + SCROLL_X, oy + 190)
        time.sleep(0.3)
        wait_stable()
    return True


def process_plaque(x, y, letter, done):
    """Клик по плашке (с повторами), открытие набора и снятие его под именем
    letter (буква известна из списка, а не из OCR шапки)."""
    img = None
    for attempt in range(3):
        click(x, y)
        img = wait_stable()
        if is_set_grid(img):
            break
        time.sleep(0.25)
    else:
        print(f"    [!] не удалось открыть набор {letter}")
        return False
    if letter not in done:
        print(f"обрабатываю набор {letter} ...")
        process_set(letter)
        done.add(letter)
    click(BACK_LEVELS[0], BACK_LEVELS[1])
    wait_stable()
    return True


def scan_current_page(done, all_letters, max_rounds=4):
    """Проходит видимые плашки текущей страницы. Буквы страницы определяются
    по алфавитной последовательности (OCR шапки ненадёжен — путает буквы)."""
    for _ in range(max_rounds):
        if done == all_letters:
            return
        img = shot_client()
        buttons = find_set_buttons(img, with_letters=True)
        letters = page_letters(buttons)
        if not letters:
            print("  [!] не удалось распознать буквы страницы — пропускаю")
            return
        progressed = False
        for b, letter in zip(buttons, letters):
            if done == all_letters:
                return
            if letter in done:
                continue
            before = len(done)
            process_plaque(b["x"], b["y"], letter, done)
            if len(done) > before:
                progressed = True
        if not progressed:
            return


def main():
    global hwnd, ox, oy
    lw.SetProcessDPIAware()
    hwnd = lw.find_lyne()
    if not hwnd:
        print("Окно LYNE не найдено. Запустите игру и попробуйте снова.")
        sys.exit(1)
    lw.activate(hwnd)
    time.sleep(0.4)
    ox, oy = lw.client_origin(hwnd)

    all_letters = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    # возобновляемость: набор готов, если есть все валидные скриншоты пазлов
    # (у A — 02..25 без 01, у остальных — 01..25).
    done = set()
    for ch in all_letters:
        needed = range(2, 26) if ch == "A" else range(1, 26)
        if all(_is_saved_puzzle(os.path.join(OUT_DIR, f"{ch}{n:02d}.png")) for n in needed):
            done.add(ch)
    if done:
        print(f"уже есть скриншоты наборов: {''.join(sorted(done))}")

    if not normalize_to_levels_list():
        print("Не удалось попасть в список наборов.")
        sys.exit(1)

    if not scroll_to_top():
        print("Не удалось прокрутить список наборов к началу.")
        sys.exit(1)
    print("список прокручен к началу")

    # Страницы: первая — уже открытый верх списка (после scroll_to_top),
    # далее клики по полосе прокрутки вниз по треку.
    pages = [None, 400, 480, 560, 640, 720, 800, 840]

    for attempt in range(2):
        for pi, py in enumerate(pages):
            if py is not None:
                pyautogui.click(ox + SCROLL_X, oy + py); time.sleep(0.5)
                wait_stable()
            img = shot_client()
            n = len(find_set_buttons(img, with_letters=False))
            print(f"--- страница {pi+1}/{len(pages)} (y={py}): плашек {n} ---")
            scan_current_page(done, all_letters)
            if done == all_letters:
                break
        if done == all_letters:
            break
        print("повторный проход с самого начала списка")
        scroll_to_top()

    missing = sorted(all_letters - done)
    if missing:
        print(f"\nНЕ ОБРАБОТАНЫ: {missing}")
    else:
        print("\nГотово: сняты все наборы A–Z.")
    print(f"Скриншоты сохранены в: {OUT_DIR}")


if __name__ == "__main__":
    while True:
        try:
            main()
            break
        except GameClosed as e:
            print(f"\n[!] {e}. Ждём, когда окно LYNE снова появится...")
            found = None
            for _ in range(300):          # ~10 минут
                time.sleep(2)
                try:
                    found = lw.find_lyne()
                except Exception:
                    found = None
                if found:
                    break
            if not found:
                print("Окно LYNE так и не появилось. Выход.")
                sys.exit(1)
            print("Окно LYNE найдено — даём игре загрузиться и продолжаем "
                  "(сначала прокрутка списка к самому верху).")
            time.sleep(1.5)
            try:
                lw.activate(found)
            except Exception:
                pass
            time.sleep(0.3)