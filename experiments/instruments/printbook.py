"""Render one handbook section per A4 page and add the three workshop sheets."""

import re
import subprocess
from math import radians, tan
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from .pack import ASSETS, BOOK, PDF

TMP = Path("tmp/pdfs")
FONTS = Path("/System/Library/Fonts/Supplemental")
INK = "#17334b"
TEAL = "#007469"
PALE = "#e7f3f1"
GOLD = "#953c13"
GRAY = "#486174"
RULE = "#b3c9ce"
REG = "Arial"
BOLD = "ArialB"


def box(x, y, w, h, fill=None, stroke=None):
    if fill:
        canvas.setFillColor(HexColor(fill))
    if stroke:
        canvas.setStrokeColor(HexColor(stroke))
    canvas.setLineWidth(0.16 * mm)
    canvas.rect(x * mm, (297 - y - h) * mm, w * mm, h * mm, stroke=bool(stroke), fill=bool(fill))


def line(x, y, r, b, color=RULE, width=0.2):
    canvas.setStrokeColor(HexColor(color))
    canvas.setLineWidth(width * mm)
    canvas.line(x * mm, (297 - y) * mm, r * mm, (297 - b) * mm)


def txt(x, y, s, pt=10, c=INK, font=REG, align="left"):
    if not render:
        return
    canvas.setFillColor(HexColor(c))
    canvas.setFont(font, pt)
    method = {
        "left": canvas.drawString,
        "mid": canvas.drawCentredString,
        "right": canvas.drawRightString,
    }[align]
    method(x * mm, (297 - y) * mm, s)


def heading(i, title):
    canvas.bookmarkPage(f"p{i}")
    canvas.addOutlineEntry(title, f"p{i}")
    box(16, 12, 10, 2, TEAL)
    txt(30, 14, "KEUM     /     ОПТИЧЕСКИЕ ИЗМЕРЕНИЯ", 8, TEAL, BOLD)
    txt(194, 14, f"{i:02}   /   18", 9, TEAL, BOLD, "right")
    pt = 21
    while pdfmetrics.stringWidth(title, BOLD, pt) > 178 * mm:
        pt -= 0.25
    txt(16, 29, title, pt, INK, BOLD)
    line(16, 277, 194, 277)
    txt(16, 284, "Лабораторный и полевой практикум     /     Редакция 1.0", 8, GRAY)
    txt(194, 284, "A4    /    Печать 100 %", 8, GRAY, BOLD, "right")


def wrap(s, width, pt, font=REG):
    out = []
    row = ""
    for word in s.split():
        trial = (row + " " + word).strip()
        if pdfmetrics.stringWidth(trial, font, pt) > width * mm:
            if not row:
                raise ValueError(word)
            out.append(row)
            row = word
        else:
            row = trial
    return [*out, row]


def drawlines(x, y, rows, pt, gap, c=INK, font=REG):
    for i, s in enumerate(rows):
        txt(x, y + i * gap, s, pt, c, font)


def content(lines, size):
    tab = False
    y = 36.0
    code = False
    for s in lines:
        if not s:
            continue
        if s.startswith("```"):
            code = not code
            if not code:
                y += 3
            continue
        if code:
            pt = min(9.2, 170 * mm / (len(s) * 0.6))
            if render:
                box(16, y, 178, 7, INK)
            txt(19, y + 4.8, s, pt, "#ffffff", "Courier")
            y += 7
        elif s.startswith("!["):
            path = ASSETS / Path(s.split("(")[1][:-1]).name
            if render:
                png = TMP / (path.stem + ".png")
                subprocess.run(["rsvg-convert", "-w", "1800", "-o", str(png), str(path)], check=True)
                canvas.drawImage(
                    str(png), 16 * mm, (297 - y - 42.52) * mm, width=178 * mm, height=42.52 * mm
                )
            y += 46
        elif s.startswith("### "):
            txt(16, y + 5.4, s[4:], size + 2, TEAL, BOLD)
            y += 8.7
        elif s.startswith("|"):
            cells = [v.strip() for v in s.strip("|").split("|")]
            if cells[0].startswith("--"):
                continue
            if not tab:
                widths = {
                    2: [54, 124],
                    3: [47, 35, 96],
                    4: [49, 54, 49, 26],
                    6: [24, 38, 26, 26, 26, 38],
                }[len(cells)]
                if cells[0] == "Пара":
                    widths = [24, 54, 51, 49]
            pt = size - 1.05
            font = REG if tab else BOLD
            vals = [wrap(v, w - 4, pt, font) for w, v in zip(widths, cells, strict=True)]
            gap = pt * 0.445
            height = max(map(len, vals)) * gap + 2.7
            if render:
                if not tab:
                    box(16, y, 178, height, PALE)
                line(16, y + height, 194, y + height)
                x = 16
                for rows, w in zip(vals, widths, strict=True):
                    drawlines(x + 1.6, y + gap, rows, pt, gap, INK if tab else TEAL, font)
                    x += w
            y += height
            tab = True
            continue
        elif s.startswith("> "):
            rows = wrap(s[2:], 169, size - 0.45, BOLD)
            h = len(rows) * size * 0.47 + 5
            if render:
                box(16, y, 178, h, "#fff2e4")
                box(16, y, 1, h, GOLD)
                drawlines(20, y + size * 0.47 + 1, rows, size - 0.45, size * 0.47, GOLD, BOLD)
            y += h + 3
        elif s.startswith("- ["):
            title, url = s[3:-1].split("](")
            if render:
                canvas.linkURL(url, (16 * mm, (297 - y - 6) * mm, 194 * mm, (297 - y) * mm), relative=0)
            txt(16, y + 4, title, size - 0.75, TEAL, BOLD)
            y += 6.7
        else:
            num = re.match(r"^(\d+)\. ", s)
            x = 24 if num else 16
            if num:
                txt(16, y + size * 0.36, num[1] + ".", size, TEAL, BOLD)
            rows = wrap(s[num.end() :] if num else s, 194 - x, size)
            drawlines(x, y + size * 0.36, rows, size, size * 0.485)
            y += len(rows) * size * 0.485 + 2.5
        tab = False
    return y


def table(y, xs, labels, n, dy, pt=9):
    box(xs[0], y, xs[-1] - xs[0], 9, PALE)
    for x in xs:
        line(x, y, x, y + 9 + n * dy)
    for i in range(n + 1):
        line(xs[0], y + 9 + i * dy, xs[-1], y + 9 + i * dy)
    for x, s in zip(xs[:-1], labels, strict=True):
        txt(x + 1.5, y + 5.8, s, pt, TEAL, BOLD)


def masks():
    heading(16, "Маски и шкала в натуральную величину")
    txt(
        16,
        41,
        "Отключите подгонку. Сверьте обе длины 100 мм. При искажении перенесите размеры вручную.",
        10,
    )
    line(55, 53, 155, 53, INK)
    for i in range(11):
        line(55 + 10 * i, 51, 55 + 10 * i, 55, INK)
    txt(105, 50, "100 мм", 9, TEAL, BOLD, "mid")
    for x, title, shift in [(21, "У источника", 150 * tan(radians(5))), (83, "У кюветы", 0)]:
        txt(x + 20, 66, title, 10, TEAL, BOLD, "mid")
        box(x, 71, 40, 77, None, INK)
        for i in range(4):
            y = 81 + 12.5 + 10 * i - shift
            box(x + 17.5, y - 0.2, 5, 0.4, "#000000")
            txt(x + 4, y + 1, str(i + 1), 8, GRAY)
        for a in (0, 30):
            line(x + a, 81, x + a + 10, 81, TEAL)
        txt(x + 20, 155, "40 × 77 мм", 9, INK, REG, "mid")
    txt(168, 66, "Экран", 10, TEAL, BOLD, "mid")
    for x in (154, 182):
        line(x, 71, x, 171, INK)
    for j in range(101):
        line(154, 71 + j, 154 + (7 if j % 10 == 0 else 4 if j % 5 == 0 else 2), 71 + j, INK, 0.14)
        if j % 10 == 0:
            txt(177, 72 + j, str(j), 8, INK, REG, "right")
    txt(16, 166, "Чёрные штрихи обозначают открытые щели 5 × 0,4 мм.", 10, INK, BOLD)
    txt(16, 173, "Совместите риски у боковых краёв с поверхностью воды.", 10)
    txt(
        16,
        187,
        "Контрольная линейка ____________   X ________ мм   Y ________ мм   Дата __________________",
        10,
    )
    txt(16, 201, "Проверка размеров после сборки", 13, TEAL, BOLD)
    table(208, [16, 77, 104, 144, 194], ["Параметр", "Номинал", "Измерено", "Поправка"], 4, 11)
    for i, (name, nom) in enumerate(
        [
            ("База щелей", "150 мм"),
            ("Перепад центров", "13,12 мм"),
            ("Длина внутри", "400 мм"),
            ("Ширина внутри", "25 мм"),
        ]
    ):
        txt(18, 224 + i * 11, name)
        txt(79, 224 + i * 11, nom)


def logs():
    heading(17, "Журнал одной заливки")
    txt(
        16,
        41,
        "Код __________   Оператор _____________________   Дата ____________   Начало UTC __________",
    )
    txt(
        16,
        51,
        "Экран __________   Зонд __________   Температура воды ______ °C   Конец заливки UTC __________",
    )
    table(
        58,
        [16, 36, 64, 92, 118, 143, 161, 194],
        ["Вход", "Вода до", "Вода после", "Раствор", "Сдвиг", "± мм", "Кадры"],
        4,
        9,
    )
    for j in range(4):
        txt(18, 73 + j * 9, str(12.5 + 10 * j).replace(".", ","))
    txt(16, 112, "Профиль от поверхности вниз   /   укажите время пробы и температуру", 10, TEAL, BOLD)
    table(
        117,
        [16, 39, 62, 90, 116, 149, 194],
        ["z, мм", "Проба", "UTC", "°C", "n при 589 нм", "Примечание"],
        20,
        7,
    )
    for j in range(20):
        txt(18, 131 + j * 7, str(2.5 + j * 5).replace(".", ","), 9)
    canvas.showPage()
    heading(18, "Полевой журнал двух уровней")
    for i, s in enumerate(
        [
            "Место _____________________   Координаты _____________________   Дата ________________",
            "Операторы __________________________   Часы UTC __________   Высотная основа ___________",
            "Низ __________ м   Перепад __________ м   Ошибка высоты ______ м   Разнос по плану ______ м",
            "A __________________   B __________________   Калибровки ______________________________",
        ]
    ):
        txt(16, 41 + i * 10, s)
    txt(16, 84, "Прямые отсчёты при 633 нм   /   одна строка на синхронную пару", 11, TEAL, BOLD)
    table(
        90,
        [16, 36, 60, 98, 136, 157, 175, 194],
        ["Низ/верх", "UTC", "n внизу", "n вверху", "± ppm", "Дрейф", "Файл"],
        6,
        10,
        8,
    )
    for j in range(6):
        txt(18, 105.5 + j * 10, "AB" if j % 2 == 0 else "BA")
    txt(16, 169, "Дрейф отношения в ppm. Запишите контроль рядом до и после опыта.", 9, GRAY)
    txt(16, 181, "Метеоданные   /   одно окно на два уровня", 11, TEAL, BOLD)
    table(
        187,
        [16, 45, 77, 105, 128, 154, 194],
        ["UTC", "Уровень, ID", "кПа", "°C", "Влажн. %", "Ветер, фон"],
        4,
        10,
    )
    for j in range(4):
        txt(47, 202 + j * 10, "Низ" if j % 2 == 0 else "Верх")
    for j, s in enumerate(["Контроль до", "Контроль после", "Отказы и причины"]):
        txt(16, 246 + 10 * j, s, 9, GRAY)
        line(49, 246 + 10 * j, 194, 246 + 10 * j)


def build():
    global render, canvas
    for name, file in [(REG, "Arial.ttf"), (BOLD, "Arial Bold.ttf")]:
        pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
    TMP.mkdir(exist_ok=True, parents=True)
    PDF.parent.mkdir(exist_ok=True, parents=True)
    canvas = Canvas(str(PDF), pagesize=A4, invariant=1)
    canvas.setTitle("Изготовление приборов и проведение измерений")
    canvas.setAuthor("KEUM")
    pages = BOOK.read_text().split("\n## ")[1:]
    if len(pages) != 15:
        raise ValueError("Check page count")
    for i, page in enumerate(pages, 1):
        title, *lines = page.strip().splitlines()
        title = title.split(". ", 1)[1]
        render = False
        size = 11.6
        while content(lines, size) > 274:
            size -= 0.1
            if size < 8.5:
                raise ValueError(title)
        render = True
        heading(i, title)
        print(i, round(size, 1), round(content(lines, size), 1))
        canvas.showPage()
    masks()
    canvas.showPage()
    logs()
    canvas.showPage()
    canvas.save()


if __name__ == "__main__":
    build()
