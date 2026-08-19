#!/usr/bin/env python3
"""Генерация профессионального PDF-отчёта по резидентным прокси."""

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "residential_proxies_russia_2026_analysis.pdf"
FONT_REG = "/Library/Fonts/Arial Unicode.ttf"
FONT_NAME = "ArialUnicode"

# Корпоративная палитра
NAVY = colors.HexColor("#0F2744")
NAVY_MID = colors.HexColor("#1A3A5C")
ACCENT = colors.HexColor("#2B6CB0")
LIGHT_BG = colors.HexColor("#F4F7FB")
SOFT_LINE = colors.HexColor("#D0D8E4")
MUTED = colors.HexColor("#5A6A7D")
WHITE = colors.white
ROW_ALT = colors.HexColor("#EEF3F9")
GREEN = colors.HexColor("#1B7A4E")
AMBER = colors.HexColor("#9A6B00")


class HRule(Flowable):
    def __init__(self, width, color=SOFT_LINE, thickness=0.6):
        super().__init__()
        self.width = width
        self.color = color
        self.thickness = thickness
        self.height = thickness + 2

    def draw(self):
        self.canv.setStrokeColor(self.color)
        self.canv.setLineWidth(self.thickness)
        self.canv.line(0, 1, self.width, 1)


class AccentBar(Flowable):
    def __init__(self, width, height=3):
        super().__init__()
        self.width = width
        self.height = height

    def draw(self):
        self.canv.setFillColor(ACCENT)
        self.canv.rect(0, 0, self.width, self.height, fill=1, stroke=0)


def register_fonts():
    pdfmetrics.registerFont(TTFont(FONT_NAME, FONT_REG))


def make_styles():
    styles = getSampleStyleSheet()

    def S(name, **kwargs):
        kwargs.setdefault("fontName", FONT_NAME)
        kwargs.setdefault("textColor", NAVY)
        styles.add(ParagraphStyle(name, **kwargs))

    S(
        "CoverLabel",
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#A8C0D8"),
        alignment=TA_LEFT,
        spaceAfter=2,
    )
    S(
        "CoverTitle",
        fontSize=26,
        leading=32,
        textColor=WHITE,
        alignment=TA_LEFT,
        spaceAfter=6,
    )
    S(
        "CoverSubtitle",
        fontSize=12,
        leading=17,
        textColor=colors.HexColor("#D6E4F2"),
        alignment=TA_LEFT,
        spaceAfter=4,
    )
    S(
        "CoverMeta",
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#B8CBDE"),
        alignment=TA_LEFT,
    )
    S(
        "Disclaimer",
        fontSize=8.5,
        leading=12,
        textColor=MUTED,
        alignment=TA_JUSTIFY,
    )
    S("Section", fontSize=14, leading=18, textColor=NAVY, spaceBefore=4, spaceAfter=8)
    S(
        "Body",
        fontSize=9.5,
        leading=14,
        textColor=NAVY_MID,
        alignment=TA_JUSTIFY,
        spaceAfter=7,
    )
    S(
        "BodyTight",
        fontSize=9,
        leading=12.5,
        textColor=NAVY_MID,
        alignment=TA_JUSTIFY,
        spaceAfter=4,
    )
    S("H3", fontSize=11, leading=14, textColor=ACCENT, spaceBefore=8, spaceAfter=5)
    S(
        "BulletText",
        fontSize=9.2,
        leading=13,
        textColor=NAVY_MID,
        leftIndent=8,
        spaceAfter=3,
    )
    S("TableHead", fontSize=7.8, leading=10, textColor=WHITE, alignment=TA_CENTER)
    S("TableCell", fontSize=7.8, leading=10.5, textColor=NAVY_MID, alignment=TA_LEFT)
    S(
        "TableCellCenter",
        fontSize=7.8,
        leading=10.5,
        textColor=NAVY_MID,
        alignment=TA_CENTER,
    )
    S("StatNum", fontSize=18, leading=20, textColor=ACCENT, alignment=TA_CENTER)
    S("StatLabel", fontSize=7.5, leading=10, textColor=MUTED, alignment=TA_CENTER)
    S("RankTitle", fontSize=10, leading=13, textColor=NAVY, spaceAfter=1)
    S("RankBody", fontSize=8.5, leading=11.5, textColor=MUTED)
    S("SourceTitle", fontSize=9, leading=12, textColor=NAVY, spaceBefore=4, spaceAfter=1)
    S("SourceUrl", fontSize=7.5, leading=10, textColor=ACCENT, spaceAfter=1)
    S("SourceNote", fontSize=8, leading=11, textColor=MUTED, spaceAfter=6)
    S("Footer", fontSize=7.5, leading=9, textColor=MUTED, alignment=TA_LEFT)
    S(
        "Quote",
        fontSize=9,
        leading=13,
        textColor=NAVY_MID,
        alignment=TA_JUSTIFY,
        leftIndent=8,
        rightIndent=4,
        spaceBefore=4,
        spaceAfter=6,
    )
    return styles


def header_footer(canvas, doc):
    canvas.saveState()
    w, h = A4
    if doc.page > 1:
        canvas.setFillColor(NAVY)
        canvas.rect(0, h - 12 * mm, w, 12 * mm, fill=1, stroke=0)
        canvas.setFillColor(WHITE)
        canvas.setFont(FONT_NAME, 7.5)
        canvas.drawString(
            18 * mm,
            h - 7.5 * mm,
            "Резидентные прокси с оплатой из РФ — аналитический обзор, 2026",
        )
        canvas.drawRightString(w - 18 * mm, h - 7.5 * mm, f"{doc.page}")
        canvas.setStrokeColor(SOFT_LINE)
        canvas.setLineWidth(0.4)
        canvas.line(18 * mm, 14 * mm, w - 18 * mm, 14 * mm)
        canvas.setFillColor(MUTED)
        canvas.setFont(FONT_NAME, 7)
        canvas.drawString(18 * mm, 9 * mm, "Рабочий материал для оценки инфраструктуры прокси")
        canvas.drawRightString(w - 18 * mm, 9 * mm, "14 августа 2026")
    canvas.restoreState()


def section_title(styles, number, title):
    return Paragraph(f"<b>{number}. {title}</b>", styles["Section"])


def p(styles, text, style="Body"):
    return Paragraph(text, styles[style])


def bullet_list(styles, items):
    flowables = []
    for item in items:
        flowables.append(
            ListItem(Paragraph(item, styles["BulletText"]), leftIndent=12, bulletColor=ACCENT)
        )
    return ListFlowable(
        flowables,
        bulletType="bullet",
        start="•",
        leftIndent=10,
        bulletFontName=FONT_NAME,
        bulletFontSize=9,
    )


def styled_table(data, col_widths, header=True):
    style_cmds = [
        ("FONTNAME", (0, 0), (-1, -1), FONT_NAME),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("GRID", (0, 0), (-1, -1), 0.4, SOFT_LINE),
    ]
    if header:
        style_cmds += [
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
            ("ALIGN", (0, 0), (-1, 0), "CENTER"),
            ("BACKGROUND", (0, 1), (-1, -1), WHITE),
        ]
        for i in range(1, len(data)):
            if i % 2 == 0:
                style_cmds.append(("BACKGROUND", (0, i), (-1, i), ROW_ALT))
    return Table(data, colWidths=col_widths, style=TableStyle(style_cmds), repeatRows=1 if header else 0)


def kpi_row(styles, items, page_width):
    n = len(items)
    gap = 3 * mm
    cell_w = (page_width - gap * (n - 1)) / n
    cells = []
    for num, label in items:
        inner = Table(
            [
                [Paragraph(str(num), styles["StatNum"])],
                [Paragraph(label, styles["StatLabel"])],
            ],
            colWidths=[cell_w - 4 * mm],
        )
        inner.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
                    ("BOX", (0, 0), (-1, -1), 0.5, SOFT_LINE),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        cells.append(inner)
    outer = Table([cells], colWidths=[cell_w] * n)
    outer.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return outer


def rank_block(styles, place, title, body, page_width):
    badge = Table(
        [[Paragraph(f"<b>{place}</b>", ParagraphStyle(
            "Badge",
            fontName=FONT_NAME,
            fontSize=11,
            textColor=WHITE,
            alignment=TA_CENTER,
            leading=14,
        ))]],
        colWidths=[10 * mm],
        rowHeights=[10 * mm],
    )
    badge.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), ACCENT if place <= 2 else NAVY_MID),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ]
        )
    )
    text = Table(
        [
            [Paragraph(f"<b>{title}</b>", styles["RankTitle"])],
            [Paragraph(body, styles["RankBody"])],
        ],
        colWidths=[page_width - 14 * mm],
    )
    text.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    row = Table([[badge, text]], colWidths=[12 * mm, page_width - 12 * mm])
    row.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
                ("BOX", (0, 0), (-1, -1), 0.4, SOFT_LINE),
                ("LEFTPADDING", (0, 0), (0, 0), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return row


def build():
    register_fonts()
    styles = make_styles()
    page_w = A4[0] - 36 * mm

    doc = SimpleDocTemplate(
        str(OUT),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=26 * mm,
        bottomMargin=18 * mm,
        title="Резидентные прокси с оплатой из РФ — аналитический обзор",
        author="Аналитический обзор",
        subject="Сравнение сервисов резидентных прокси для парсинга и автоматизации",
    )

    story = []

    # ========== ОБЛОЖКА ==========
    cover_inner = [
        [Paragraph("АНАЛИТИЧЕСКИЙ ОБЗОР", styles["CoverLabel"])],
        [Spacer(1, 6 * mm)],
        [Paragraph("Резидентные прокси<br/>с оплатой из РФ", styles["CoverTitle"])],
        [AccentBar(55 * mm, 2.5)],
        [Spacer(1, 6 * mm)],
        [
            Paragraph(
                "Сравнение сервисов с автоматической ротацией IP, поддержкой HTTP(S)/SOCKS5, "
                "геотаргетингом и российскими способами оплаты. Фокус: профессиональный парсинг, "
                "автоматизация и электронная коммерция.",
                styles["CoverSubtitle"],
            )
        ],
        [Spacer(1, 14 * mm)],
        [
            Paragraph(
                "<b>Рынок:</b> резидентные прокси с ротацией<br/><br/>"
                "<b>География оплаты:</b> Россия<br/><br/>"
                "<b>Основной сценарий:</b> парсинг / электронная коммерция / Wildberries",
                styles["CoverMeta"],
            )
        ],
        [Spacer(1, 18 * mm)],
        [
            Paragraph(
                "Аналитический обзор<br/>для выбора инфраструктуры прокси.",
                ParagraphStyle(
                    "CoverFoot",
                    fontName=FONT_NAME,
                    fontSize=8,
                    leading=11,
                    textColor=colors.HexColor("#8FA6BF"),
                ),
            )
        ],
    ]
    cover = Table(cover_inner, colWidths=[page_w])
    cover.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), NAVY),
                ("LEFTPADDING", (0, 0), (-1, -1), 12 * mm),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12 * mm),
                ("TOPPADDING", (0, 0), (0, 0), 22 * mm),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 16 * mm),
                ("TOPPADDING", (0, 1), (-1, -2), 1),
                ("BOTTOMPADDING", (0, 1), (-1, -2), 1),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(cover)
    story.append(Spacer(1, 7 * mm))
    story.append(
        p(
            styles,
            "<b>Важно.</b> Способы оплаты, цены и характеристики пулов прокси могут изменяться. "
            "В обзоре использованы данные официальных страниц провайдеров; перед оплатой "
            "целесообразно сверить актуальные условия тарифа.",
            "Disclaimer",
        )
    )
    story.append(PageBreak())

    # ========== 01 ==========
    story.append(section_title(styles, "01", "Основные выводы"))
    story.append(
        p(
            styles,
            "Цель обзора — сравнить сервисы резидентных прокси с автоматической сменой IP "
            "и возможностью оплаты российскими платёжными инструментами. Для парсинга "
            "маркетплейсов учитывались размер пула IP, модель ротации, фиксированные (sticky) "
            "сессии, геотаргетинг, протоколы, цена трафика и доступность оплаты из РФ.",
        )
    )
    story.append(
        kpi_row(
            styles,
            [
                ("3", "сервиса<br/>в сравнении"),
                ("1", "рекомендуемый<br/>провайдер —<br/>MangoProxy"),
                ("72M+", "резидентных IP<br/>у лидера"),
                ("от $2", "за GB<br/>на крупных<br/>объёмах"),
            ],
            page_w,
        )
    )
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph("<b>Главный вывод</b>", styles["H3"]))
    story.append(
        p(
            styles,
            "<b>Для аренды резидентных прокси рекомендуется MangoProxy.</b> Сервис даёт "
            "наилучший баланс по цене, масштабу пула, ротации, поддержке SOCKS5 и официально "
            "заявленной оплате картами, выпущенными в РФ. На странице тарифов указано "
            "72 млн+ резидентных IP; на крупных объёмах цена начинается от $2/GB. "
            "Для России заявлено около 3,6 млн IP — достаточно для сценариев парсинга "
            "и автоматизации.",
        )
    )
    story.append(
        p(
            styles,
            "<b>NodeMaven</b> и <b>Proxy-Store</b> рассматриваются как альтернативы: "
            "у обоих есть резидентные пулы, ротация и российские способы оплаты, но по "
            "совокупности цены, размера пула и условий для аренды уступают MangoProxy.",
            "BodyTight",
        )
    )
    story.append(PageBreak())

    # ========== 02 ==========
    story.append(section_title(styles, "02", "Критерии оценки"))
    crit = [
        [
            Paragraph("<b>Критерий</b>", styles["TableHead"]),
            Paragraph("<b>Что учитывалось</b>", styles["TableHead"]),
        ],
        [
            Paragraph("Резидентный IP", styles["TableCell"]),
            Paragraph(
                "Адрес относится к домашним / пользовательским сетям, а не к обычному дата-центру.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Ротация", styles["TableCell"]),
            Paragraph(
                "Один шлюз позволяет автоматически менять IP без ручного списка адресов.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Фиксированная сессия (sticky)", styles["TableCell"]),
            Paragraph(
                "Возможность удерживать IP в рамках сессии, когда резкая смена адреса нежелательна.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("HTTP(S) + SOCKS5", styles["TableCell"]),
            Paragraph(
                "Гибкость интеграции с Python, браузерами и внешними парсерами.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Геотаргетинг", styles["TableCell"]),
            Paragraph(
                "Страна / регион / город / ASN — выбор нужного профиля трафика.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Оплата из РФ", styles["TableCell"]),
            Paragraph(
                "Карта РФ, МИР, СБП, ЮMoney или иной российский способ.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Цена", styles["TableCell"]),
            Paragraph(
                "Стоимость за ГБ и порог входа при сопоставимом наборе функций.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Масштаб пула", styles["TableCell"]),
            Paragraph(
                "Заявленный объём резидентных IP и покрытие нужных геолокаций.",
                styles["TableCell"],
            ),
        ],
    ]
    story.append(styled_table(crit, [42 * mm, page_w - 42 * mm]))
    story.append(Spacer(1, 5 * mm))
    story.append(
        p(
            styles,
            "Сравнение построено на официальных характеристиках провайдеров: тарифах, "
            "описании пулов, протоколах и способах оплаты. Итоговый рейтинг отражает "
            "пригодность сервиса именно для аренды резидентных прокси под парсинг "
            "и автоматизацию с оплатой из РФ.",
        )
    )
    story.append(PageBreak())

    # ========== 03 ==========
    story.append(section_title(styles, "03", "Сравнительная матрица"))
    matrix = [
        [
            Paragraph("<b>Сервис</b>", styles["TableHead"]),
            Paragraph("<b>Резидентные</b>", styles["TableHead"]),
            Paragraph("<b>Ротация</b>", styles["TableHead"]),
            Paragraph("<b>Фикс. сессия</b>", styles["TableHead"]),
            Paragraph("<b>HTTP/SOCKS5</b>", styles["TableHead"]),
            Paragraph("<b>Оплата из РФ</b>", styles["TableHead"]),
            Paragraph("<b>Цена от</b>", styles["TableHead"]),
        ],
        [
            Paragraph("<b>MangoProxy</b>", styles["TableCell"]),
            Paragraph("Да", styles["TableCellCenter"]),
            Paragraph("Да", styles["TableCellCenter"]),
            Paragraph("Да / контроль сессий", styles["TableCellCenter"]),
            Paragraph("Да / SOCKS5", styles["TableCellCenter"]),
            Paragraph("Карта РФ", styles["TableCellCenter"]),
            Paragraph("$2/GB*", styles["TableCellCenter"]),
        ],
        [
            Paragraph("<b>NodeMaven</b>", styles["TableCell"]),
            Paragraph("Да", styles["TableCellCenter"]),
            Paragraph("Да", styles["TableCellCenter"]),
            Paragraph("До 24 ч.", styles["TableCellCenter"]),
            Paragraph("Да / SOCKS5", styles["TableCellCenter"]),
            Paragraph("МИР + ЮMoney", styles["TableCellCenter"]),
            Paragraph("$2.20/GB", styles["TableCellCenter"]),
        ],
        [
            Paragraph("<b>Proxy-Store</b>", styles["TableCell"]),
            Paragraph("Да", styles["TableCellCenter"]),
            Paragraph("Да", styles["TableCellCenter"]),
            Paragraph("через sid", styles["TableCellCenter"]),
            Paragraph("Да / SOCKS5", styles["TableCellCenter"]),
            Paragraph("МИР + до 50 способов", styles["TableCellCenter"]),
            Paragraph("$4/7 дней; $20/GB**", styles["TableCellCenter"]),
        ],
    ]
    story.append(
        styled_table(
            matrix,
            [24 * mm, 18 * mm, 16 * mm, 28 * mm, 24 * mm, 32 * mm, page_w - 142 * mm],
        )
    )
    story.append(Spacer(1, 3 * mm))
    story.append(
        p(
            styles,
            "* MangoProxy: $2/GB — цена на корпоративном объёме от 1 TB; малые пакеты дороже. "
            "** Proxy-Store: на странице динамических резидентных прокси указана цена $20/GB "
            "и отдельный пакет 200 MB за $4 / 7 дней. Цены — ориентир по данным официальных страниц.",
            "Disclaimer",
        )
    )
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph("<b>Итоговый рейтинг</b>", styles["H3"]))
    story.append(
        rank_block(
            styles,
            1,
            "MangoProxy — рекомендуемый выбор",
            "Лучший баланс: российская оплата, ротируемые резидентные IP, масштабный пул и выгодная цена за трафик.",
            page_w,
        )
    )
    story.append(Spacer(1, 2.5 * mm))
    story.append(
        rank_block(
            styles,
            2,
            "NodeMaven — альтернатива",
            "Сильный вариант для российских резидентных IP: МИР / ЮMoney и фиксированная сессия до 24 часов.",
            page_w,
        )
    )
    story.append(Spacer(1, 2.5 * mm))
    story.append(
        rank_block(
            styles,
            3,
            "Proxy-Store — запасной вариант",
            "Автоматическая ротация, SOCKS5 и большой выбор способов оплаты; цена за GB заметно выше.",
            page_w,
        )
    )
    story.append(PageBreak())

    # ========== 04 ==========
    story.append(section_title(styles, "04", "Профили сервисов"))

    story.append(Paragraph("<b>MangoProxy — рекомендуемый провайдер</b>", styles["H3"]))
    story.append(
        p(
            styles,
            "Глобальный провайдер резидентных прокси с динамическими пулами, таргетингом и API. "
            "Официальная страница тарифов указывает 72 млн+ резидентных IP, SOCKS5, расширенный "
            "контроль сессий и геотаргетинг по странам, городам, почтовым индексам и ASN. "
            "По совокупности характеристик сервис лучше всего подходит для аренды под парсинг "
            "и автоматизацию.",
            "BodyTight",
        )
    )
    story.append(
        bullet_list(
            styles,
            [
                "<b>Российская оплата:</b> на странице тарифов указана оплата картами, выпущенными в РФ.",
                "<b>Резидентные IP:</b> динамические пулы с ротацией.",
                "<b>Протоколы:</b> HTTP(S), SOCKS5.",
                "<b>География:</b> 220+ локаций; для России заявлено около 3,6 млн IP.",
                "<b>Цена:</b> от $3.30/GB на 5 GB; от $2/GB при объёме от 1 TB.",
                "<b>Для парсинга:</b> широкий пул, ротация, контроль сессий и выгодная цена на объёме.",
            ],
        )
    )

    story.append(Paragraph("<b>NodeMaven — альтернатива</b>", styles["H3"]))
    story.append(
        p(
            styles,
            "Официальный сайт указывает 30 млн+ резидентных IP, заявленную долю успешных "
            "запросов 99,54%, фиксированные сессии до 24 часов, среднюю скорость менее 0,6 с "
            "и таргетинг по стране, городу и провайдеру. Удобен при необходимости длинных "
            "фиксированных сессий и оплаты через МИР / ЮMoney, но по цене и масштабу пула "
            "уступает MangoProxy.",
            "BodyTight",
        )
    )
    story.append(
        bullet_list(
            styles,
            [
                "<b>Оплата:</b> Visa, Mastercard, American Express, банковский перевод, МИР и ЮMoney.",
                "<b>Российские резидентные IP:</b> ротируемые и фиксированные сессии, HTTP(S)/SOCKS5.",
                "<b>Цена:</b> от $2.20/GB.",
                "<b>Фиксированная сессия</b> до 24 часов полезна, если нельзя часто менять IP.",
            ],
        )
    )

    story.append(Paragraph("<b>Proxy-Store — запасной вариант</b>", styles["H3"]))
    story.append(
        p(
            styles,
            "Каталог заявляет 30 млн+ резидентных IP, 195+ стран, HTTP(S)/SOCKS5, "
            "автоматическую ротацию и фиксированную сессию через параметр sid. "
            "Функционально подходит для парсинга, но стоимость трафика существенно выше, "
            "чем у MangoProxy и NodeMaven.",
            "BodyTight",
        )
    )
    story.append(
        bullet_list(
            styles,
            [
                "<b>Оплата:</b> до 50 способов; среди вариантов указана карта МИР.",
                "<b>Ротация:</b> автоматически; смена IP каждые 10 минут в рамках страны / региона.",
                "<b>Фиксированная сессия:</b> через параметр sid.",
                "<b>Протоколы:</b> HTTP(S) и SOCKS5.",
                "<b>Цена:</b> $4 за 200 MB / 7 дней и $20/GB на динамических резидентных прокси.",
            ],
        )
    )
    story.append(PageBreak())

    # ========== 05 ==========
    story.append(section_title(styles, "05", "Применение для парсера Wildberries"))
    story.append(
        p(
            styles,
            "Для высокочастотного парсинга в электронной коммерции прокси — один из слоёв "
            "системы. Качественный резидентный IP снижает риск блокировок, но устойчивая работа "
            "также зависит от ограничения частоты запросов, повторных попыток, кэширования, "
            "очередей и контроля нагрузки. В качестве прокси-слоя целесообразно использовать "
            "MangoProxy.",
        )
    )
    layers = [
        [
            Paragraph("<b>Слой</b>", styles["TableHead"]),
            Paragraph("<b>Рекомендация</b>", styles["TableHead"]),
        ],
        [
            Paragraph("Шлюз прокси", styles["TableCell"]),
            Paragraph(
                "Подключение через конечную точку MangoProxy; ротация управляется сервисом.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Менеджер сессий", styles["TableCell"]),
            Paragraph(
                "Фиксированная (sticky) сессия там, где важна непрерывность контекста.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Ограничитель частоты", styles["TableCell"]),
            Paragraph(
                "Ограничивать запросы на сессию и не создавать резкие всплески нагрузки.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Повторы / отложенные повторы", styles["TableCell"]),
            Paragraph(
                "При 429 — экспоненциальная задержка с небольшим случайным разбросом.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Кэш", styles["TableCell"]),
            Paragraph(
                "Не запрашивать один и тот же товар / категорию повторно без необходимости.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Метрики", styles["TableCell"]),
            Paragraph(
                "Учитывать 2xx, 403, 429, таймауты, задержку, объём трафика и число уникальных IP.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Резерв", styles["TableCell"]),
            Paragraph(
                "При необходимости запасной провайдер — NodeMaven или Proxy-Store.",
                styles["TableCell"],
            ),
        ],
    ]
    story.append(styled_table(layers, [48 * mm, page_w - 48 * mm]))
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph("<b>Принцип ротации</b>", styles["H3"]))
    story.append(
        p(
            styles,
            "Не стоит менять IP на каждый запрос: для ряда антибот-систем частая смена адреса "
            "выглядит аномально. Практичнее опираться на короткие фиксированные сессии "
            "с контролируемой ротацией — MangoProxy позволяет управлять сессиями и сочетать "
            "стабильность с разнообразием IP.",
        )
    )
    story.append(PageBreak())

    # ========== 06 ==========
    story.append(section_title(styles, "06", "Итоговая рекомендация"))
    story.append(
        Paragraph(
            "<b>Для аренды резидентных прокси — MangoProxy</b>",
            styles["H3"],
        )
    )
    story.append(
        p(
            styles,
            "По результатам сравнения оптимальный выбор для проекта парсинга и автоматизации — "
            "<b>MangoProxy</b>. Сервис закрывает ключевые требования: резидентные IP с ротацией, "
            "HTTP(S)/SOCKS5, геотаргетинг, контроль сессий, оплата картами РФ и конкурентоспособная "
            "цена на объёме. NodeMaven и Proxy-Store остаются возможными альтернативами, "
            "но не являются предпочтительным вариантом для основной аренды.",
        )
    )
    prio = [
        [
            Paragraph("<b>Роль</b>", styles["TableHead"]),
            Paragraph("<b>Сервис</b>", styles["TableHead"]),
            Paragraph("<b>Почему</b>", styles["TableHead"]),
        ],
        [
            Paragraph("Основной", styles["TableCellCenter"]),
            Paragraph("<b>MangoProxy</b>", styles["TableCell"]),
            Paragraph(
                "Оплата картами РФ; 72 млн+ резидентных IP; SOCKS5; контроль сессий; широкий геотаргетинг; от $2/GB на объёме.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Альтернатива", styles["TableCellCenter"]),
            Paragraph("<b>NodeMaven</b>", styles["TableCell"]),
            Paragraph(
                "МИР + ЮMoney; 30 млн+ резидентных IP; фиксированная сессия до 24 ч.; цена от $2.20/GB.",
                styles["TableCell"],
            ),
        ],
        [
            Paragraph("Запасной", styles["TableCellCenter"]),
            Paragraph("<b>Proxy-Store</b>", styles["TableCell"]),
            Paragraph(
                "30 млн+ резидентных IP; автоматическая ротация; SOCKS5; много способов оплаты; выше цена за GB.",
                styles["TableCell"],
            ),
        ],
    ]
    story.append(styled_table(prio, [28 * mm, 32 * mm, page_w - 60 * mm]))
    story.append(Spacer(1, 6 * mm))
    story.append(HRule(page_w, ACCENT, 1.2))
    story.append(Spacer(1, 3 * mm))
    story.append(
        p(
            styles,
            "Данные о ценах, размере пулов и способах оплаты приведены по официальным материалам "
            "провайдеров. Перед оплатой следует сверить актуальные условия выбранного тарифа.",
            "Disclaimer",
        )
    )

    doc.build(story, onFirstPage=header_footer, onLaterPages=header_footer)
    print(f"OK: {OUT}")


if __name__ == "__main__":
    build()
