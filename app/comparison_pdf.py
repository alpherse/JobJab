"""Generate the public comparison as a landscape A4 document in memory."""
import re
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from threading import Lock
from urllib.parse import quote

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

MSK = timezone(timedelta(hours=3), "MSK")
FONT_DIR = Path(__file__).with_name("fonts")
REGULAR, BOLD = "JJ-Regular", "JJ-Bold"
pdfmetrics.registerFont(TTFont(REGULAR, str(FONT_DIR / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont(BOLD, str(FONT_DIR / "DejaVuSans-Bold.ttf")))
# ReportLab shares dynamic font objects within one process.
_render_lock = Lock()
WIDTH, HEIGHT = landscape(A4)
MARGIN, LABEL = 34, 138
BLUE, INK, MUTED = "#0054ED", "#081E40", "#536580"
FIELDS = (
    ("Работодатель", "company"), ("Зарплата", "salary"),
    ("Регион", "region"), ("Формат работы", "work_format"),
    ("Уровень опыта", "experience_level"), ("Источник", "source"),
    ("Дата публикации", "published_at"), ("Статус", "status"),
)


def display(item, key):
    value = item[key]
    if key == "work_format" and value == "office":
        return "В офисе"
    if key == "salary":
        return value.replace(" RUB", " ₽", 1).replace("–", " – ", 1)
    return value


def wrap(text, width, font, size):
    # Draw plain text, never interpret vacancy content as markup.
    lines, line = [], ""
    for match in re.finditer(r"[^\s-]*-+|[^\s-]+", text):
        word = match.group()
        separator = " " if line and text[match.start()-1].isspace() else ""
        trial = line + separator + word
        if pdfmetrics.stringWidth(trial, font, size) <= width:
            line = trial
            continue
        if line:
            lines.append(line)
        line = ""
        for char in word:
            if line and pdfmetrics.stringWidth(line + char, font, size) > width:
                lines.append(line)
                line = ""
            line += char
    return lines + [line]


def build_report(items, differences=False):
    with _render_lock:
        return _render(items, differences)


def _render(items, differences):
    output = BytesIO()
    doc = Canvas(output, pagesize=(WIDTH, HEIGHT), pageCompression=1)
    doc.setTitle("Сравнение вакансий — JobJab")
    doc.setAuthor("JobJab")
    stamp = datetime.now(MSK).strftime("%d.%m.%Y   %H:%M МСК")
    column = (WIDTH - 2 * MARGIN - LABEL) / len(items)
    widths = [LABEL] + [column] * len(items)

    def text(x, y, value, font=REGULAR, size=10, color=INK):
        doc.setFillColor(HexColor(color))
        doc.setFont(font, size)
        doc.drawString(x, y, value)

    def start_page():
        text(MARGIN, HEIGHT - 45, "JobJab", BOLD, 18, BLUE)
        text(MARGIN + 95, HEIGHT - 45, "Сравнение вакансий", BOLD, 18)
        text(WIDTH - MARGIN - 129, HEIGHT - 43, stamp, REGULAR, 10, MUTED)
        if differences:
            text(MARGIN, 24, "Только различия", REGULAR, 9, MUTED)
        return HEIGHT - 69

    y = start_page()

    def row(label, values, *, header=False, links=False, highlight=False):
        nonlocal y
        fonts = [BOLD] + [BOLD if header or label == "Зарплата" else REGULAR] * len(items)
        size = 11 if header else 10
        cells = [wrap(v, w - 20, f, size) for v, w, f in zip([label] + values, widths, fonts)]
        count = max(map(len, cells))
        offset = 0
        while offset < count:
            room = int((y - 47 - 20) // 14)
            if room < 1 or (count - offset > room and y < HEIGHT - 69 and offset == 0):
                doc.showPage()
                y = start_page()
                if not header:
                    for i in range(len(items)):
                        text(MARGIN + LABEL + i * column + 10, y, f"Вакансия {i+1}", BOLD, 10, BLUE)
                    y -= 12
                room = int((y - 47 - 20) // 14)
            take = min(count - offset, room)
            height = 20 + 14 * take
            x = MARGIN
            for i, (lines, w, font) in enumerate(zip(cells, widths, fonts)):
                fill = BLUE if header else ("#EAF2FF" if highlight else "#F4F7FB" if not i else "#FFFFFF")
                doc.setFillColor(HexColor(fill))
                doc.setStrokeColor(HexColor("#D8E3F3" if not header else "#719FFD"))
                doc.setLineWidth(0.5)
                doc.rect(x, y - height, w, height, fill=1)
                url = items[i-1]["original_url"] if links and i else None
                color = "#FFFFFF" if header else BLUE if url else INK
                for n, line in enumerate(lines[offset:offset+take]):
                    text(x + 10, y - 20 - 14 * n, line, font, size, color)
                if url:
                    doc.linkURL(quote(url, safe=":/?#[]@!$&'()*+,;=%"), (x, y-height, x+w, y), thickness=0)
                x += w
            y -= height
            offset += take

    row("Вакансия", [f"{i}. {item['title']}" for i, item in enumerate(items, 1)], header=True)
    visible = 0
    for label, key in FIELDS:
        values = [display(item, key) for item in items]
        if differences and len(set(values)) == 1:
            continue
        row(label, values, highlight=key == "salary")
        visible += 1
    if not visible:
        row("Сравнение", ["Различий нет"] * len(items))
    row("Объявление", ["Открыть ↗" if item["original_url"] else "Недоступно" for item in items], links=True)
    doc.save()
    return output.getvalue()
