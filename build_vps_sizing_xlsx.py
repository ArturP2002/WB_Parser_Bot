#!/usr/bin/env python3
"""Расчёт мощности VPS под архитектуру WBBotUpdate и генерация Excel."""

from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, PieChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.series import DataPoint
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.formatting.rule import FormulaRule

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "Расчёт_мощности_VPS_WBBot.xlsx"

# --- Параметры из кода (core/config.py, main.py) ---
HOT_FETCH_CONCURRENCY = 100
HOT_PROCESS_CONCURRENCY = 20
HOT_CYCLE_TARGET_SEC = 2.0
BOOTSTRAP_MAX_PAGES = 10
PRODUCTS_PER_PAGE = 100
BOOTSTRAP_MAX_PRODUCTS = BOOTSTRAP_MAX_PAGES * PRODUCTS_PER_PAGE  # 1000
BOOTSTRAP_MAX_CONCURRENT = 1
MAX_TASKS_PER_USER = 100
PROXY_COUNT = 1000
PROXY_RATE_LIMIT = 5  # req/s per proxy
DB_POOL_SIZE = 10
DB_MAX_OVERFLOW = 20
DB_MAX_CONNECTIONS_APP = DB_POOL_SIZE + DB_MAX_OVERFLOW  # 30 main
PARSER_NULLPOOL_PEAK = HOT_PROCESS_CONCURRENCY  # до 20 соединений парсера
MODEL_NAME = "intfloat/multilingual-e5-small"
RELEVANCE_AI_BATCH = 64

# Оценка RAM, МБ
RAM = {
    "os": 900,
    "python_base": 350,
    "torch_e5_small": 700,
    "curl_sessions_peak": 600,  # накопление сессий по прокси при активной ротации
    "postgres": 1024,
    "redis": 384,
    "logs_buffers_headroom": 1200,
}

# Сценарии нагрузки (активные задачи после bootstrap)
SCENARIOS = [
    {
        "name": "Старт / MVP",
        "users": 10,
        "tasks": 30,
        "desc": "Небольшой запуск, до ~30 активных поисков",
    },
    {
        "name": "Рабочая нагрузка",
        "users": 40,
        "tasks": 120,
        "desc": "Типичная эксплуатация: десятки пользователей, 100+ задач",
    },
    {
        "name": "Пик по конфигу",
        "users": 80,
        "tasks": 300,
        "desc": "Семафор HOT_FETCH=100 насыщен; цикл может растягиваться",
    },
]


def thin_border():
    s = Side(style="thin", color="B0B8C4")
    return Border(left=s, right=s, top=s, bottom=s)


def style_header(ws, row, cols, fill="0F2744"):
    f = PatternFill("solid", fgColor=fill)
    font = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
    for c in range(1, cols + 1):
        cell = ws.cell(row=row, column=c)
        cell.fill = f
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border()


def style_body(ws, r1, r2, cols):
    font = Font(name="Calibri", size=10)
    for r in range(r1, r2 + 1):
        for c in range(1, cols + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = font
            cell.border = thin_border()
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            if r % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="EEF3F9")


def autosize(ws, widths):
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def calc_scenario(tasks: int) -> dict:
    """Расчёт нагрузки на сценарий активных bootstrapped-задач."""
    parallel_fetches = min(tasks, HOT_FETCH_CONCURRENCY)
    # Теоретический пик req/s при цикле 2с: parallel / cycle
    # Если tasks > 100, цикл удлиняется: batches * latency
    # Принимаем среднюю latency fetch ~0.8–1.5с; для оценки берём 1.0с
    avg_fetch_latency = 1.0
    if tasks <= HOT_FETCH_CONCURRENCY:
        cycle_sec = max(HOT_CYCLE_TARGET_SEC, avg_fetch_latency)
        req_per_cycle = tasks
    else:
        batches = (tasks + HOT_FETCH_CONCURRENCY - 1) // HOT_FETCH_CONCURRENCY
        cycle_sec = batches * avg_fetch_latency
        req_per_cycle = tasks
    req_per_sec = req_per_cycle / cycle_sec
    # Продукты в RAM на цикл (page-1): ~100 на задачу, но параллельно process=20
    products_in_flight = min(tasks, HOT_PROCESS_CONCURRENCY) * PRODUCTS_PER_PAGE
    # Postgres connections peak
    db_peak = DB_MAX_CONNECTIONS_APP + min(tasks, PARSER_NULLPOOL_PEAK)
    # Bootstrap one task
    bootstrap_products = BOOTSTRAP_MAX_PRODUCTS
    bootstrap_search_req = BOOTSTRAP_MAX_PAGES
    bootstrap_cards_req = (bootstrap_products + 29) // 30  # batch 30
    return {
        "parallel_fetches": parallel_fetches,
        "cycle_sec": round(cycle_sec, 2),
        "req_per_sec": round(req_per_sec, 1),
        "products_in_flight": products_in_flight,
        "db_peak": db_peak,
        "bootstrap_products": bootstrap_products,
        "bootstrap_http": bootstrap_search_req + bootstrap_cards_req,
    }


def build():
    wb = Workbook()

    # ========== 1. РЕКОМЕНДАЦИЯ ==========
    ws = wb.active
    ws.title = "01_Рекомендация"

    title_font = Font(name="Calibri", bold=True, size=16, color="0F2744")
    h2 = Font(name="Calibri", bold=True, size=12, color="1A3A5C")
    body = Font(name="Calibri", size=11, color="1A3A5C")
    accent_fill = PatternFill("solid", fgColor="E8F5E9")
    warn_fill = PatternFill("solid", fgColor="FFF3E0")
    navy_fill = PatternFill("solid", fgColor="0F2744")

    ws["A1"] = "Расчёт мощности VPS для проекта WBBot (мониторинг цен Wildberries)"
    ws["A1"].font = title_font
    ws.merge_cells("A1:F1")
    ws.row_dimensions[1].height = 28

    ws["A3"] = "ИТОГОВАЯ РЕКОМЕНДАЦИЯ"
    ws["A3"].font = Font(name="Calibri", bold=True, size=13, color="FFFFFF")
    ws["A3"].fill = navy_fill
    ws.merge_cells("A3:F3")

    rec = [
        ("Рекомендуемый тариф", "4 vCPU / 8 GB RAM / 40–60 GB SSD NVMe"),
        ("Минимум для запуска", "2 vCPU / 4 GB RAM / 30 GB SSD (без запаса на рост)"),
        ("С запасом на рост", "6–8 vCPU / 16 GB RAM / 80 GB SSD"),
        ("GPU", "Не требуется (модель работает на CPU)"),
        ("ОС", "Ubuntu 22.04/24.04 LTS"),
        ("Размещение компонентов", "Один VPS: приложение + PostgreSQL + Redis"),
    ]
    for i, (k, v) in enumerate(rec, start=4):
        ws.cell(row=i, column=1, value=k).font = Font(name="Calibri", bold=True, size=11)
        ws.cell(row=i, column=2, value=v).font = body
        ws.merge_cells(start_row=i, start_column=2, end_row=i, end_column=6)
        for c in range(1, 7):
            ws.cell(row=i, column=c).fill = accent_fill
            ws.cell(row=i, column=c).border = thin_border()

    ws["A11"] = "Почему именно такая мощность"
    ws["A11"].font = h2
    ws.merge_cells("A11:F11")

    reasons = [
        "1. Архитектура — один процесс Python: Telegram-бот + нотификатор в главном цикле и парсер в отдельном потоке. Отдельный кластер приложений не нужен.",
        "2. Главный потребитель RAM — модель intfloat/multilingual-e5-small (PyTorch на CPU, ~0,6–0,8 ГБ) плюс PostgreSQL и Redis на той же машине.",
        "3. Главный потребитель CPU/сети — горячий цикл парсера: до 100 параллельных запросов к WB каждые ~2 с (HOT_FETCH_CONCURRENCY=100).",
        "4. Сессии curl_cffi создаются на каждый прокси и не вытесняются; при пуле ~1000 прокси возможен рост RAM — заложен запас ~0,5–0,8 ГБ.",
        "5. 4 vCPU дают запас: asyncio + TLS + потоки PyTorch при encode; 2 vCPU — только для старта с малым числом задач.",
        "6. 8 ГБ RAM: сумма компонентов (~4,5–5,5 ГБ) + запас под пики bootstrap и рост числа задач. 4 ГБ — впритык.",
        "7. SSD 40–60 ГБ: ОС, зависимости, кэш Hugging Face (~0,5 ГБ), PostgreSQL, логи loguru (30/90 дней).",
    ]
    for i, text in enumerate(reasons, start=12):
        ws.cell(row=i, column=1, value=text).font = body
        ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=6)
        ws.row_dimensions[i].height = 32

    ws["A20"] = "Что НЕ нужно"
    ws["A20"].font = h2
    for i, text in enumerate(
        [
            "• GPU — модель e5-small работает на CPU",
            "• Отдельный балансировщик / несколько инстансов приложения — в коде монолит python main.py",
            "• Браузерный стек (Chrome/Playwright) — используется curl_cffi с impersonate=chrome",
            "• Публичный HTTP API — входящие порты: только SSH; исходящие — WB, Telegram, SOCKS5-прокси",
        ],
        start=21,
    ):
        ws.cell(row=i, column=1, value=text).font = body
        ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=6)
        ws.cell(row=i, column=1).fill = warn_fill

    autosize(ws, [28, 22, 14, 14, 14, 14])

    # ========== 2. АРХИТЕКТУРА / ВХОДНЫЕ ==========
    ws2 = wb.create_sheet("02_Параметры_из_кода")
    ws2["A1"] = "Входные параметры из архитектуры и кода"
    ws2["A1"].font = title_font
    ws2.merge_cells("A1:D1")

    headers = ["Параметр", "Значение", "Источник", "Влияние на VPS"]
    for c, h in enumerate(headers, 1):
        ws2.cell(row=3, column=c, value=h)
    style_header(ws2, 3, 4)

    rows = [
        ("Модель запуска", "1 процесс: bot + notifier + parser-thread", "main.py", "Один инстанс приложения"),
        ("HOT_FETCH_CONCURRENCY", HOT_FETCH_CONCURRENCY, "core/config.py", "Пик параллельных HTTP к WB"),
        ("HOT_PROCESS_CONCURRENCY", HOT_PROCESS_CONCURRENCY, "core/config.py", "Пик параллельной записи в БД/AI"),
        ("HOT_CYCLE_TARGET_SECONDS", HOT_CYCLE_TARGET_SEC, "core/config.py", "Целевая частота опроса"),
        ("BOOTSTRAP_MAX_PAGES", BOOTSTRAP_MAX_PAGES, "core/config.py", "Глубина первичного скана"),
        ("Товаров на странице WB", PRODUCTS_PER_PAGE, "WB API", "До 1000 товаров на bootstrap"),
        ("BOOTSTRAP_MAX_CONCURRENT", BOOTSTRAP_MAX_CONCURRENT, "core/config.py", "Глубокий скан по 1 задаче"),
        ("MAX_TASKS_PER_USER", MAX_TASKS_PER_USER, "bot/services/task_service.py", "Верхняя граница на пользователя"),
        ("Пул прокси", PROXY_COUNT, "proxies.txt", "Ротация / антибан, не throughput"),
        ("PROXY_RATE_LIMIT_PER_SEC", PROXY_RATE_LIMIT, "core/config.py", "Лимит на один прокси"),
        ("Модель релевантности", MODEL_NAME, "core/config.py", "Основной расход RAM/CPU"),
        ("RELEVANCE_AI_BATCH_SIZE", RELEVANCE_AI_BATCH, "core/config.py", "Размер батча encode"),
        ("PostgreSQL pool", f"{DB_POOL_SIZE}+{DB_MAX_OVERFLOW}", "database/db.py", "До 30 соединений бота"),
        ("Parser DB pool", "NullPool", "main.py", "До +20 соединений на process"),
        ("Redis", "Streams + кэш снимков", "infrastructure/redis", "Очередь уведомлений"),
        ("Браузер / Selenium", "Нет (curl_cffi)", "http_client.py", "Экономия RAM vs headless Chrome"),
        ("GPU", "Не используется", "filters.py", "Только CPU"),
    ]
    for i, row in enumerate(rows, start=4):
        for c, v in enumerate(row, 1):
            ws2.cell(row=i, column=c, value=v)
    style_body(ws2, 4, 3 + len(rows), 4)
    autosize(ws2, [28, 42, 28, 36])

    # ========== 3. РАСЧЁТ НАГРУЗКИ ==========
    ws3 = wb.create_sheet("03_Расчёт_нагрузки")
    ws3["A1"] = "Расчёт нагрузки по сценариям (на основе кода)"
    ws3["A1"].font = title_font
    ws3.merge_cells("A1:H1")

    ws3["A2"] = (
        f"Формулы: parallel_fetches = min(задачи, {HOT_FETCH_CONCURRENCY}); "
        f"при задачах ≤ {HOT_FETCH_CONCURRENCY} цикл ≈ max({HOT_CYCLE_TARGET_SEC} с, latency); "
        f"req/s ≈ задачи / длительность_цикла. Bootstrap: до {BOOTSTRAP_MAX_PRODUCTS} товаров, 1 задача за раз."
    )
    ws3["A2"].font = Font(name="Calibri", size=9, italic=True, color="5A6A7D")
    ws3.merge_cells("A2:H2")

    h3 = [
        "Сценарий",
        "Пользователи",
        "Активные задачи",
        "Паралл. fetch",
        "Длина цикла, с",
        "Запросов WB/с",
        "Товаров в обработке",
        "Пик соединений БД",
    ]
    for c, h in enumerate(h3, 1):
        ws3.cell(row=4, column=c, value=h)
    style_header(ws3, 4, 8)

    calc_rows = []
    for i, sc in enumerate(SCENARIOS):
        m = calc_scenario(sc["tasks"])
        calc_rows.append(m)
        r = 5 + i
        vals = [
            sc["name"],
            sc["users"],
            sc["tasks"],
            m["parallel_fetches"],
            m["cycle_sec"],
            m["req_per_sec"],
            m["products_in_flight"],
            m["db_peak"],
        ]
        for c, v in enumerate(vals, 1):
            ws3.cell(row=r, column=c, value=v)
    style_body(ws3, 5, 4 + len(SCENARIOS), 8)

    ws3["A9"] = "Пояснения к сценариям"
    ws3["A9"].font = h2
    for i, sc in enumerate(SCENARIOS, start=10):
        ws3.cell(row=i, column=1, value=f"{sc['name']}: {sc['desc']}").font = body
        ws3.merge_cells(start_row=i, start_column=1, end_row=i, end_column=8)

    ws3["A14"] = "Bootstrap одной новой задачи"
    ws3["A14"].font = h2
    boot = calc_scenario(1)
    boot_rows = [
        ("Макс. страниц поиска", BOOTSTRAP_MAX_PAGES),
        ("Макс. товаров", BOOTSTRAP_MAX_PRODUCTS),
        ("HTTP-запросов (search + cards)", boot["bootstrap_http"]),
        ("Параллельных bootstrap", BOOTSTRAP_MAX_CONCURRENT),
        ("AI encode", "все названия товаров батчами по 64"),
    ]
    for c, h in enumerate(["Показатель", "Значение"], 1):
        ws3.cell(row=15, column=c, value=h)
    style_header(ws3, 15, 2)
    for i, (k, v) in enumerate(boot_rows, start=16):
        ws3.cell(row=i, column=1, value=k)
        ws3.cell(row=i, column=2, value=v)
    style_body(ws3, 16, 15 + len(boot_rows), 2)

    # Chart: req/s by scenario
    chart1 = BarChart()
    chart1.type = "col"
    chart1.title = "Нагрузка на WB API, запросов/с"
    chart1.y_axis.title = "запросов/с"
    chart1.x_axis.title = None
    data = Reference(ws3, min_col=6, min_row=4, max_row=4 + len(SCENARIOS))
    cats = Reference(ws3, min_col=1, min_row=5, max_row=4 + len(SCENARIOS))
    chart1.add_data(data, titles_from_data=True)
    chart1.set_categories(cats)
    chart1.shape = 4
    chart1.width = 15
    chart1.height = 8
    ws3.add_chart(chart1, "A22")

    chart2 = BarChart()
    chart2.type = "col"
    chart2.title = "Длительность горячего цикла, с"
    chart2.y_axis.title = "секунды"
    data2 = Reference(ws3, min_col=5, min_row=4, max_row=4 + len(SCENARIOS))
    chart2.add_data(data2, titles_from_data=True)
    chart2.set_categories(cats)
    chart2.width = 15
    chart2.height = 8
    ws3.add_chart(chart2, "E22")

    autosize(ws3, [20, 14, 16, 14, 16, 14, 18, 16])

    # ========== 4. RAM ==========
    ws4 = wb.create_sheet("04_Расчёт_RAM")
    ws4["A1"] = "Разложение потребления оперативной памяти"
    ws4["A1"].font = title_font
    ws4.merge_cells("A1:D1")

    ws4["A2"] = (
        "Оценка для одного VPS с приложением, PostgreSQL и Redis. "
        "Модель e5-small — главный фиксированный расход приложения."
    )
    ws4["A2"].font = Font(name="Calibri", size=9, italic=True, color="5A6A7D")
    ws4.merge_cells("A2:D2")

    for c, h in enumerate(["Компонент", "RAM, МБ", "RAM, ГБ", "Комментарий"], 1):
        ws4.cell(row=4, column=c, value=h)
    style_header(ws4, 4, 4)

    ram_items = [
        ("ОС (Ubuntu + сервисы)", RAM["os"], "Базовое потребление системы"),
        ("Python: бот + notifier + парсер", RAM["python_base"], "aiogram, SQLAlchemy, код"),
        ("PyTorch + multilingual-e5-small", RAM["torch_e5_small"], "Фильтр релевантности названий"),
        ("curl_cffi-сессии (прокси)", RAM["curl_sessions_peak"], "Сессия на прокси, рост при ротации"),
        ("PostgreSQL 15", RAM["postgres"], "shared_buffers + соединения"),
        ("Redis 7", RAM["redis"], "Streams, снимки цен, dedup"),
        ("Запас / пики / логи", RAM["logs_buffers_headroom"], "Bootstrap, кэш, фрагментация"),
    ]
    for i, (name, mb, note) in enumerate(ram_items, start=5):
        ws4.cell(row=i, column=1, value=name)
        ws4.cell(row=i, column=2, value=mb)
        ws4.cell(row=i, column=3, value=round(mb / 1024, 2))
        ws4.cell(row=i, column=4, value=note)
    style_body(ws4, 5, 4 + len(ram_items), 4)

    total_mb = sum(RAM.values())
    total_row = 5 + len(ram_items)
    ws4.cell(row=total_row, column=1, value="ИТОГО оценка").font = Font(bold=True, name="Calibri")
    ws4.cell(row=total_row, column=2, value=total_mb).font = Font(bold=True, name="Calibri")
    ws4.cell(row=total_row, column=3, value=round(total_mb / 1024, 2)).font = Font(bold=True, name="Calibri")
    ws4.cell(row=total_row, column=4, value="Нужен тариф с запасом выше этой суммы").font = Font(
        bold=True, name="Calibri"
    )
    for c in range(1, 5):
        ws4.cell(row=total_row, column=c).fill = accent_fill
        ws4.cell(row=total_row, column=c).border = thin_border()

    ws4.cell(row=total_row + 2, column=1, value="Вывод по RAM").font = h2
    conclusions = [
        f"Суммарная оценка ≈ {round(total_mb/1024, 1)} ГБ полезной нагрузки.",
        "Тариф 4 ГБ — возможен только на старте с урезанным shared_buffers Postgres и контролем числа задач; риск OOM.",
        "Тариф 8 ГБ — рекомендуемый: покрывает сумму + запас ~30–40%.",
        "Тариф 16 ГБ — если планируется рост до сотен задач и накопление сессий/данных.",
    ]
    for i, t in enumerate(conclusions, start=total_row + 3):
        ws4.cell(row=i, column=1, value=t).font = body
        ws4.merge_cells(start_row=i, start_column=1, end_row=i, end_column=4)

    pie = PieChart()
    pie.title = "Структура RAM"
    labels = Reference(ws4, min_col=1, min_row=5, max_row=4 + len(ram_items))
    data = Reference(ws4, min_col=2, min_row=4, max_row=4 + len(ram_items))
    pie.add_data(data, titles_from_data=True)
    pie.set_categories(labels)
    pie.dataLabels = DataLabelList()
    pie.dataLabels.showPercent = True
    pie.dataLabels.showVal = False
    pie.dataLabels.showCatName = False
    pie.width = 16
    pie.height = 10
    ws4.add_chart(pie, "A24")

    autosize(ws4, [36, 12, 12, 48])

    # ========== 5. CPU ==========
    ws5 = wb.create_sheet("05_Расчёт_CPU")
    ws5["A1"] = "Расчёт потребности в CPU"
    ws5["A1"].font = title_font
    ws5.merge_cells("A1:D1")

    for c, h in enumerate(["Нагрузка", "Характер", "Оценка vCPU", "Пояснение"], 1):
        ws5.cell(row=3, column=c, value=h)
    style_header(ws5, 3, 4)

    cpu_rows = [
        ("asyncio: бот + notifier", "Низкая / I/O", 0.3, "Long polling Telegram, Redis Streams"),
        ("HTTP fetch (до 100 параллельно)", "Средняя / сеть+TLS", 1.0, "curl_cffi, SOCKS5, JSON parse"),
        ("Обработка (до 20)", "Средняя", 0.5, "Фильтры, запись в Postgres/Redis"),
        ("sentence-transformers encode", "Высокая / CPU", 1.5, "Блокирует поток парсера; PyTorch threads"),
        ("PostgreSQL", "Средняя", 0.5, "Индексы, записи цен, уведомления"),
        ("Redis + ОС", "Низкая", 0.2, "Streams, кэш"),
        ("Запас под пики bootstrap", "Пиковая", 0.5, "AI по ~1000 названиям одной задачи"),
    ]
    for i, row in enumerate(cpu_rows, start=4):
        for c, v in enumerate(row, 1):
            ws5.cell(row=i, column=c, value=v)
    style_body(ws5, 4, 3 + len(cpu_rows), 4)

    cpu_total = sum(r[2] for r in cpu_rows)
    tr = 4 + len(cpu_rows)
    ws5.cell(row=tr, column=1, value="Сумма оценок").font = Font(bold=True, name="Calibri")
    ws5.cell(row=tr, column=3, value=round(cpu_total, 1)).font = Font(bold=True, name="Calibri")
    ws5.cell(row=tr, column=4, value="Округляем вверх до тарифных линеек 2 / 4 / 8 vCPU").font = Font(
        bold=True, name="Calibri"
    )
    for c in range(1, 5):
        ws5.cell(row=tr, column=c).fill = accent_fill
        ws5.cell(row=tr, column=c).border = thin_border()

    ws5["A14"] = "Рекомендация по vCPU"
    ws5["A14"].font = h2
    for i, (tier, text) in enumerate(
        [
            ("2 vCPU", "Только старт / MVP при ≤30 задачах; encode будет конкурировать с сетью"),
            ("4 vCPU", "Рекомендуется: комфортный запас под hot-цикл и AI"),
            ("6–8 vCPU", "Рост до сотен задач, частые bootstrap, запас под PyTorch threads"),
        ],
        start=15,
    ):
        ws5.cell(row=i, column=1, value=tier).font = Font(bold=True, name="Calibri")
        ws5.cell(row=i, column=2, value=text).font = body
        ws5.merge_cells(start_row=i, start_column=2, end_row=i, end_column=4)

    chart_cpu = BarChart()
    chart_cpu.type = "bar"
    chart_cpu.title = "Вклад нагрузок в потребность CPU (vCPU)"
    data = Reference(ws5, min_col=3, min_row=3, max_row=3 + len(cpu_rows))
    cats = Reference(ws5, min_col=1, min_row=4, max_row=3 + len(cpu_rows))
    chart_cpu.add_data(data, titles_from_data=True)
    chart_cpu.set_categories(cats)
    chart_cpu.width = 18
    chart_cpu.height = 10
    ws5.add_chart(chart_cpu, "A19")

    autosize(ws5, [34, 18, 14, 52])

    # ========== 6. ДИСК И СЕТЬ ==========
    ws6 = wb.create_sheet("06_Диск_и_сеть")
    ws6["A1"] = "Диск и сеть"
    ws6["A1"].font = title_font

    for c, h in enumerate(["Статья диска", "Объём", "Комментарий"], 1):
        ws6.cell(row=3, column=c, value=h)
    style_header(ws6, 3, 3)
    disk = [
        ("ОС + пакеты", "8–12 ГБ", "Ubuntu LTS"),
        ("Python venv / зависимости", "3–5 ГБ", "torch, sentence-transformers"),
        ("Кэш Hugging Face (e5-small)", "~0,5 ГБ", "Первая загрузка модели"),
        ("PostgreSQL данные (старт)", "2–5 ГБ", "Рост с историей цен"),
        ("PostgreSQL (1 год, рост)", "10–30 ГБ", "Зависит от числа товаров/пользователей"),
        ("Redis AOF/RDB (опц.)", "0,5–2 ГБ", "Если persistence включён"),
        ("Логи loguru", "2–8 ГБ", "30 дней app + 90 дней errors, zip"),
        ("Запас", "10 ГБ", "Обновления, бэкапы"),
    ]
    for i, row in enumerate(disk, start=4):
        for c, v in enumerate(row, 1):
            ws6.cell(row=i, column=c, value=v)
    style_body(ws6, 4, 3 + len(disk), 3)

    ws6["A14"] = "Рекомендация по диску: 40–60 ГБ NVMe SSD на старте; 80+ ГБ при активном росте данных."
    ws6["A14"].font = Font(name="Calibri", bold=True, size=11, color="1B7A4E")
    ws6.merge_cells("A14:C14")

    ws6["A16"] = "Сеть"
    ws6["A16"].font = h2
    net = [
        "Исходящий трафик: Wildberries API, SOCKS5-прокси, Telegram Bot API, Hugging Face (первый запуск).",
        "Входящий: только SSH (и опционально мониторинг). Публичный веб-порт не нужен.",
        f"Пиковая исходящая нагрузка: до ~{HOT_FETCH_CONCURRENCY} параллельных TLS-сессий; "
        f"при рабочей нагрузке ориентир {calc_scenario(120)['req_per_sec']}–"
        f"{calc_scenario(300)['req_per_sec']} req/s к WB через прокси.",
        "Не открывать наружу порты PostgreSQL (5432) и Redis (6379).",
        "Канал 100–200 Мбит/с достаточно; важен стабильный исходящий маршрут до прокси и Telegram.",
    ]
    for i, t in enumerate(net, start=17):
        ws6.cell(row=i, column=1, value=t).font = body
        ws6.merge_cells(start_row=i, start_column=1, end_row=i, end_column=3)
        ws6.row_dimensions[i].height = 28

    autosize(ws6, [32, 16, 48])

    # ========== 7. СРАВНЕНИЕ ТАРИФОВ ==========
    ws7 = wb.create_sheet("07_Сравнение_тарифов")
    ws7["A1"] = "Сравнение вариантов VPS и выбор"
    ws7["A1"].font = title_font
    ws7.merge_cells("A1:G1")

    for c, h in enumerate(
        ["Вариант", "vCPU", "RAM, ГБ", "Диск, ГБ", "Оценка пригодности", "Балл (1–10)", "Вердикт"],
        1,
    ):
        ws7.cell(row=3, column=c, value=h)
    style_header(ws7, 3, 7)

    plans = [
        ("Минимум", 2, 4, 30, "Старт с малым числом задач; риск нехватки RAM", 4, "Только для MVP"),
        ("Рекомендуемый", 4, 8, 50, "Покрывает модель+БД+hot-цикл с запасом", 9, "БРАТЬ"),
        ("С запасом", 6, 16, 80, "Рост пользователей и истории цен", 8, "Если планируется рост"),
        ("Избыточный", 8, 32, 160, "Запас сильно больше текущей архитектуры", 5, "Пока не нужен"),
    ]
    for i, row in enumerate(plans, start=4):
        for c, v in enumerate(row, 1):
            cell = ws7.cell(row=i, column=c, value=v)
            if row[-1] == "БРАТЬ":
                cell.fill = accent_fill
                cell.font = Font(name="Calibri", bold=True, size=10)
    style_body(ws7, 4, 3 + len(plans), 7)
    # re-apply green on recommended after style_body
    for c in range(1, 8):
        ws7.cell(row=5, column=c).fill = accent_fill
        ws7.cell(row=5, column=c).font = Font(name="Calibri", bold=True, size=10)

    chart_score = BarChart()
    chart_score.type = "col"
    chart_score.title = "Оценка вариантов VPS (балл)"
    chart_score.y_axis.title = "балл"
    data = Reference(ws7, min_col=6, min_row=3, max_row=3 + len(plans))
    cats = Reference(ws7, min_col=1, min_row=4, max_row=3 + len(plans))
    chart_score.add_data(data, titles_from_data=True)
    chart_score.set_categories(cats)
    chart_score.width = 14
    chart_score.height = 9
    ws7.add_chart(chart_score, "A10")

    # Comparison bar for RAM vs need
    ws7["A22"] = "Сопоставление RAM тарифа с расчётной потребностью"
    ws7["A22"].font = h2
    for c, h in enumerate(["Вариант", "RAM тарифа, ГБ", "Расчётная потребность, ГБ", "Запас, ГБ"], 1):
        ws7.cell(row=23, column=c, value=h)
    style_header(ws7, 23, 4)
    need_gb = round(total_mb / 1024, 2)
    for i, (name, _cpu, ram_gb, *_rest) in enumerate(plans, start=24):
        ws7.cell(row=i, column=1, value=name)
        ws7.cell(row=i, column=2, value=ram_gb)
        ws7.cell(row=i, column=3, value=need_gb)
        ws7.cell(row=i, column=4, value=round(ram_gb - need_gb, 2))
    style_body(ws7, 24, 23 + len(plans), 4)

    chart_ram = BarChart()
    chart_ram.type = "col"
    chart_ram.grouping = "clustered"
    chart_ram.title = "RAM тарифа vs расчётная потребность"
    chart_ram.y_axis.title = "ГБ"
    data = Reference(ws7, min_col=2, min_row=23, max_col=3, max_row=23 + len(plans))
    cats = Reference(ws7, min_col=1, min_row=24, max_row=23 + len(plans))
    chart_ram.add_data(data, titles_from_data=True)
    chart_ram.set_categories(cats)
    chart_ram.width = 14
    chart_ram.height = 9
    ws7.add_chart(chart_ram, "E10")

    ws7["A30"] = (
        f"Расчётная потребность ≈ {need_gb} ГБ. У тарифа 4 ГБ запас отрицательный "
        f"({round(4 - need_gb, 1)} ГБ) — поэтому рекомендуется 8 ГБ."
    )
    ws7["A30"].font = Font(name="Calibri", bold=True, size=11, color="9A6B00")
    ws7.merge_cells("A30:G30")

    autosize(ws7, [16, 10, 12, 12, 48, 12, 18])

    # ========== 8. ЧЕКЛИСТ ==========
    ws8 = wb.create_sheet("08_Чеклист_аренды")
    ws8["A1"] = "Чеклист при аренде VPS"
    ws8["A1"].font = title_font

    checks = [
        "Тариф: 4 vCPU / 8 GB RAM / ≥40 GB NVMe",
        "ОС: Ubuntu 22.04 или 24.04 LTS",
        "Установить: Python 3.11+, PostgreSQL 15, Redis 7",
        "Открыть наружу только SSH; закрыть 5432 и 6379",
        "Исходящий доступ к WB, Telegram API, SOCKS5-прокси, Hugging Face",
        "Настроить swap 1–2 ГБ как страховку от кратковременных пиков",
        "Ограничить потоки PyTorch (OMP_NUM_THREADS=2, TORCH_NUM_THREADS=2), чтобы encode не забирал все ядра",
        "Выделить PostgreSQL shared_buffers ≈ 25% RAM (для 8 ГБ — около 1–2 ГБ)",
        "Предусмотреть место под логи и бэкапы БД",
        "Мониторить RSS процесса Python: рост без отката → накопление curl-сессий по прокси",
    ]
    for c, h in enumerate(["№", "Пункт", "Готово"], 1):
        ws8.cell(row=3, column=c, value=h)
    style_header(ws8, 3, 3)
    for i, t in enumerate(checks, start=4):
        ws8.cell(row=i, column=1, value=i - 3)
        ws8.cell(row=i, column=2, value=t)
        ws8.cell(row=i, column=3, value="☐")
    style_body(ws8, 4, 3 + len(checks), 3)
    autosize(ws8, [6, 90, 10])

    wb.save(OUT)
    print(f"OK: {OUT}")
    print(f"RAM total MB: {total_mb} (~{round(total_mb/1024, 2)} GB)")
    print(f"CPU estimate: {round(cpu_total, 1)} vCPU")
    for sc, m in zip(SCENARIOS, [calc_scenario(s["tasks"]) for s in SCENARIOS]):
        print(f"  {sc['name']}: tasks={sc['tasks']} req/s={m['req_per_sec']} cycle={m['cycle_sec']}s")


if __name__ == "__main__":
    build()
