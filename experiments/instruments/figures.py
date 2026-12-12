"""Vector assembly sketches for web and print."""

from .pack import ASSETS

INK = "#17334b"
TEAL = "#007469"
ORANGE = "#b14410"
PALE = "#cfebe5"
WHITE = "#ffffff"


def draw(name):
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="900" height="215" viewBox="0 0 900 215">',
        '<rect width="900" height="215" fill="#eff5f5"/>',
        '<g font-family="Arial, sans-serif">',
    ]

    def box(x, y, w, h, fill=WHITE, c=INK):
        parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" stroke="{c}" stroke-width="2"/>'
        )

    def line(x, y, a, b, c=INK, w=2):
        parts.append(f'<path d="M{x},{y} L{a},{b}" stroke="{c}" stroke-width="{w}"/>')

    def label(x, y, t, col=INK, size=18, align="middle"):
        parts.append(
            f'<text x="{x}" y="{y}" fill="{col}" font-size="{size}" text-anchor="{align}" font-weight="600">{t}</text>'
        )

    def pin(x, y, c=ORANGE):
        parts.append(f'<circle cx="{x}" cy="{y}" r="6" fill="{c}"/>')

    if name == "routes":
        for i, (a, b) in enumerate(
            [
                ("Кювета", "Сдвиг луча"),
                ("Метеопосты", "Оценка по погоде"),
                ("Оптические посты", "Прямой отсчёт"),
            ]
        ):
            x = 150 + 300 * i
            label(x, 39, a, TEAL, 23)
            label(x, 190, b)
            if i:
                line(x - 150, 24, x - 150, 192, "#ccdcde")
        box(70, 80, 170, 65, PALE)
        parts.append('<path d="M34,79 Q175,84 240,131" stroke="#b14410" stroke-width="4" fill="none"/>')
        line(240, 66, 240, 153, INK, 5)
        for x, y in [(397, 101), (506, 68)]:
            line(x, y, x, 154, INK, 4)
            for i in range(4):
                line(x - 29, y + 7 * i, x + 29, y + 7 * i, TEAL, 4)
            pin(x, y + 15)
        for y in (70, 136):
            box(672, y, 48, 21, INK)
            line(720, y + 10, 786, y + 10, ORANGE, 4)
            box(786, y, 36, 21, TEAL)
        line(749, 89, 749, 137, INK, 1)
    if name == "cell":
        label(304, 35, "Вид сверху   /   внутренний просвет 400 × 25", TEAL)
        box(45, 76, 518, 15)
        box(45, 134, 518, 15)
        box(45, 91, 518, 43, PALE, TEAL)
        box(35, 76, 10, 73)
        box(563, 76, 10, 73)
        label(304, 119, "Оптический путь", TEAL)
        for x in (40, 568):
            line(x, 150, x, 172)
        label(304, 185, "Два окна толщиной 3 мм")
        line(40, 172, 175, 179)
        line(568, 172, 432, 179)
        line(604, 20, 604, 195, "#c0d3d5")
        label(749, 35, "Сечение", TEAL)
        box(670, 61, 14, 114)
        box(775, 61, 14, 114)
        box(684, 76, 91, 99, PALE, TEAL)
        box(670, 175, 119, 10)
        label(730, 133, "100", TEAL)
        label(825, 73, "15 мм")
        label(835, 184, "5 мм")
    if name == "axis":
        label(152, 29, "150 мм", TEAL)
        label(561, 29, "400 мм между окнами", TEAL)
        box(66, 164, 179, 12)
        for x in (66, 239):
            box(x, 44, 6, 120)
        box(256, 36, 536, 151)
        box(262, 57, 524, 124, PALE, TEAL)
        line(792, 52, 792, 188, INK, 5)
        line(26, 52, 256, 73, ORANGE, 3)
        parts.append('<path d="M256 73 Q550 89 792 135" stroke="#b14410" stroke-width="3" fill="none"/>')
        line(256, 73, 792, 106, INK, 2)
        for x, y in [(69, 56), (242, 72), (792, 135)]:
            pin(x, y)
        label(152, 113, "5° вниз")
        label(495, 161, "Раствор", ORANGE)
        label(636, 84, "Вода")
        label(844, 63, "0 мм")
        label(844, 174, "z вниз")
        line(839, 79, 839, 144)
        line(832, 135, 839, 144)
        line(846, 135, 839, 144)
        label(155, 201, "Две маски")
        label(533, 207, "Вид сбоку, схема без масштаба", INK, 15)
    if name == "prism":
        label(156, 37, "Щели вертикальны", TEAL)
        for x in (72, 235):
            line(x, 45, x, 72, INK, 6)
            line(x, 82, x, 120, INK, 6)
        parts.append(
            '<path d="M296 132 L396 21 L442 163 Z" fill="#cfebe5" stroke="#17334b" stroke-width="3"/>'
        )
        line(35, 77, 345.5, 77, ORANGE, 4)
        line(345.5, 77, 419, 92.5, ORANGE, 4)
        line(419, 92.5, 608, 190, ORANGE, 4)
        line(419, 92.5, 613, 177, TEAL, 3)
        line(652, 89, 602, 203, INK, 6)
        label(389, 67, "60°")
        label(379, 186, "Проба")
        label(152, 153, "150 мм")
        label(669, 46, "Экран на 600 мм", TEAL)
        label(689, 153, "Вода", TEAL)
        label(689, 193, "Проба", ORANGE)
        label(682, 69, "Вид сверху, схема", INK, 16)
    if name == "probes":
        label(438, 28, "Планка 430 × 10   /   шаг 18 мм", TEAL)
        box(82, 51, 718, 10)
        box(82, 62, 718, 125, WHITE)
        box(88, 80, 706, 101, PALE, TEAL)
        for j in range(20):
            x = 126 + j * 33
            line(x, 41, x, 82.5 + j * 5, INK, 3)
            pin(x, 82.5 + j * 5, ORANGE)
        label(46, 86, "0")
        label(41, 185, "100")
        label(846, 76, "15 мм")
        label(438, 207, "Глубины от 2,5 до 97,5 мм. Пропорции условные.", INK, 16)
    if name == "swap":
        for x, t, a, b in [(265, "Первая пара", "B", "A"), (658, "После перестановки", "A", "B")]:
            label(x, 32, t, TEAL, 21)
            for y, k in [(57, a), (145, b)]:
                box(x - 66, y, 132, 34, WHITE)
                label(x, y + 24, k, TEAL if k == "A" else ORANGE, 24)
                line(x - 85, y + 36, x + 85, y + 36, INK, 4)
        label(29, 81, "Верх", INK, 19, "start")
        label(29, 170, "Низ", INK, 19, "start")
        for a, b in [(75, 162), (162, 75)]:
            line(337, a, 585, b, TEAL if b == 75 else ORANGE, 3)
            pin(585, b, TEAL if b == 75 else ORANGE)
        label(451, 206, "Один цикл. Высоты центров при смене головок сохраняются.", INK, 16)
    return "\n".join([*parts, "</g></svg>", ""])


if __name__ == "__main__":
    for key in ("routes", "cell", "axis", "prism", "probes", "swap"):
        (ASSETS / f"instruments-{key}.svg").write_text(draw(key))
