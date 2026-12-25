import os
import threading
import time
import json
import re
import html
import xml.etree.ElementTree as ET
import requests
from flask import Flask

app = Flask(__name__)

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# ==== КЛЮЧЕВЫЕ СЛОВА ДЛЯ ПОИСКА ====
SEARCH_QUERIES = [
    "бизнес-ассистент удаленно",
    "помощник руководителя удаленно",
    "бизнес-координатор удаленно",
    "координатор проектов удаленно",
    "администратор проектов удаленно",
    "операционный менеджер удаленно",
    "операционный ассистент удаленно",
    "бизнес-аналитик удаленно",
    "аналитик отчетности удаленно",
    "специалист по автоматизации бизнес-процессов удаленно",
    "финансовый ассистент удаленно",
    "специалист по сверкам удаленно",
    "менеджер по закупкам удаленно",
    "секретарь удаленно",
    "делопроизводитель удаленно",
    "специалист по работе с таблицами удаленно",
    "оператор excel удаленно",
]

# Обязательные слова в заголовке/тексте (роль)
ROLE_KEYWORDS = [
    "бизнес-ассистент", "бизнес ассистент", "бизнес-координатор", "бизнес координатор",
    "помощник руководителя", "ассистент руководителя", "ассистент ceo", "executive assistant",
    "координатор проектов", "руководитель проектов", "администратор проектов", "project administrator",
    "операционный менеджер", "операционный ассистент",
    "бизнес-аналитик", "бизнес аналитик", "аналитик отчетности", "аналитик отчётности",
    "специалист по автоматизации", "автоматизация бизнес-процессов", "автоматизация процессов",
    "финансовый ассистент", "специалист по сверкам", "сверка взаиморасчетов", "сверка взаиморасчётов", "сверки",
    "менеджер по закупкам", "специалист по закупкам", "менеджер по снабжению", "специалист по снабжению",
    "секретарь", "секретарь-референт", "документовед",
    "делопроизводитель", "специалист по документообороту",
    "специалист по работе с таблицами", "работа с таблицами", "оператор excel",
    "excel", "google sheets", "google таблицы", "аналитик данных",
    "координатор", "ассистент", "офис-менеджер", "административный менеджер"
]

# Стоп-слова (личные поручения, плохой график, нецелевые роли, высокий английский)
STOP_WORDS = [
    "личные поручения", "личного характера", "заказ билетов", "бронирование ресторан",
    "ресторан", "подарк", "клининг", "уборк", "личный водитель", "няня", "сиделка",
    "семьи", "личных дел", "курьер", "водитель", "продавец", "кассир", "промоутер",
    "колл-центр", "call-центр", "холодные звонки", "сетевой маркетинг", "страховой агент",
    "вахта", "2/2", "3/3", "6/1", "сменный график", "работа по выходным", "без выходных",
    "сутки", "английский b2", "английский c1", "english b2", "english c1",
    "свободный английский", "fluent english"
]

MIN_SALARY = 100000
MAX_SEND_PER_RUN = 15
CHECK_EVERY_HOURS = 4

SEEN_FILE = "seen.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
}


def load_seen():
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()


def save_seen(seen):
    try:
        with open(SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump(list(seen), f)
    except Exception as e:
        print("Ошибка сохранения seen.json:", e)


def parse_salary(text: str):
    """Возвращает (min_sal, max_sal) или (None, None)."""
    t = text.lower().replace("\u00a0", " ")
    nums = []
    for m in re.finditer(r'(\d{2,3}(?:[ \d]{1,4}\d)?)\s*(к|k|тыс|000|₽|руб)', t):
        raw = re.sub(r'\D', '', m.group(1))
        if not raw:
            continue
        val = int(raw)
        suffix = m.group(2)
        if suffix in ("к", "k", "тыс"):
            val *= 1000
        elif val < 1000:
            continue
        nums.append(val)
    if not nums:
        return None, None
    return min(nums), max(nums)


def is_remote(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in ("удал", "дистанц", "remote", "из дома", "home office"))


def passes_filters(title: str, company: str, description: str, source_remote_ok=False):
    full = f"{title} {company} {description}".lower()

    # 1. Стоп-слова
    if any(sw in full for sw in STOP_WORDS):
        return False, "стоп-слово/условие"

    # 2. Удалёнка
    if not source_remote_ok and not is_remote(full):
        return False, "не удалёнка"

    # 3. Соответствие роли
    if not any(kw in full for kw in ROLE_KEYWORDS):
        return False, "не по роли"

    # 4. Зарплата
    s_min, s_max = parse_salary(full)
    if s_max is not None and s_max < MIN_SALARY:
        return False, f"зп ниже {MIN_SALARY}"

    return True, "OK"


# ==== ИСТОЧНИК 1: hh.ru RSS ====
def fetch_hh_rss():
    jobs = []
    for q in SEARCH_QUERIES:
        try:
            r = requests.get(
                "https://hh.ru/search/vacancy/rss",
                params={
                    "text": q,
                    "area": "113",
                    "schedule": "remote",
                    "search_period": "3",
                },
                headers=HEADERS,
                timeout=20
            )
            if r.status_code != 200:
                print("hh rss status:", r.status_code)
                continue
            root = ET.fromstring(r.content)
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                desc = re.sub(r"<[^>]+>", " ", item.findtext("description") or "")
                desc = html.unescape(desc)
                company = ""
                parts = title.split(" — ")
                if len(parts) >= 2:
                    company = parts[-1]
                jobs.append({
                    "id": "hh_" + re.sub(r'\W+', '', link)[-40:],
                    "title": title,
                    "company": company or "hh.ru",
                    "location": "Россия (удалённо)",
                    "url": link,
                    "desc": desc,
                    "remote_ok": True
                })
        except Exception as e:
            print("Ошибка hh RSS:", e)
        time.sleep(0.5)
    return jobs


# ==== ИСТОЧНИК 2: Работа России (trudvsem.ru) ====
def fetch_trudvsem():
    jobs = []
    for query in ("удаленно", "дистанционно", "секретарь", "делопроизводитель", "аналитик"):
        try:
            r = requests.get(
                "https://opendata.trudvsem.ru/api/v1/vacancies",
                params={"text": query, "limit": 30},
                headers=HEADERS,
                timeout=20
            )
            if r.status_code != 200:
                continue
            vacancies = r.json().get("results", {}).get("vacancies", [])
            for item in vacancies:
                v = item.get("vacancy", {})
                title = v.get("job-name", "")
                company = (v.get("company") or {}).get("name", "")
                region = (v.get("region") or {}).get("name", "Россия")
                desc = f"{v.get('schedule', '')} {v.get('duty', '')} {v.get('requirements', '')}"
                jobs.append({
                    "id": "trud_" + str(v.get("id", "")),
                    "title": title,
                    "company": company,
                    "location": f"{region} (удалённо)",
                    "url": v.get("vac_url", ""),
                    "desc": desc,
                    "remote_ok": True
                })
        except Exception as e:
            print("Ошибка trudvsem:", e)
        time.sleep(0.4)
    return jobs


# ==== ИСТОЧНИК 3: Хабр Карьера ====
def fetch_habr():
    jobs = []
    for q in ("ассистент", "секретарь", "делопроизводитель", "координатор", "закупки", "excel", "аналитик", "автоматизация", "финансы"):
        try:
            r = requests.get(
                "https://career.habr.com/api/frontend/vacancies",
                params={"q": q, "remote": "true", "type": "all", "page": 1},
                headers=HEADERS,
                timeout=15
            )
            if r.status_code != 200:
                continue
            for v in (r.json().get("list", []) if isinstance(r.json(), dict) else []):
                if not v.get("remote", True):
                    continue
                comp = v.get("company") or {}
                company = comp.get("name", "") if isinstance(comp, dict) else str(comp)
                href = v.get("href") or f"/vacancies/{v.get('id', '')}"
                jobs.append({
                    "id": "habr_" + str(v.get("id", "")),
                    "title": v.get("title", ""),
                    "company": company,
                    "location": "Россия (удалённо)",
                    "url": "https://career.habr.com" + href,
                    "desc": v.get("description", "") or "",
                    "remote_ok": True
                })
        except Exception as e:
            print("Ошибка habr:", e)
        time.sleep(0.4)
    return jobs


# ==== ИСТОЧНИК 4: Публичные Telegram-каналы ====
def fetch_telegram_channels():
    channels = ["getmatch_ru", "ru_remote_jobs", "udalenka_rabota", "remote_it"]
    jobs = []
    pattern = re.compile(
        r'data-post="([^"]+)"[^>]*>.*?<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
        re.S
    )
    for ch in channels:
        try:
            r = requests.get(f"https://t.me/s/{ch}", headers=HEADERS, timeout=15)
            if r.status_code != 200:
                continue
            for post_id, raw_html in pattern.findall(r.text)[-20:]:
                text = re.sub(r"<[^>]+>", " ", raw_html)
                text = html.unescape(text)
                text = re.sub(r"\s+", " ", text).strip()
                if not text:
                    continue
                title = text[:80] + ("..." if len(text) > 80 else "")
                jobs.append({
                    "id": f"tg_{post_id}",
                    "title": title,
                    "company": f"Telegram @{ch}",
                    "location": "Россия (удалённо)",
                    "url": f"https://t.me/{post_id}",
                    "desc": text,
                    "remote_ok": True
                })
        except Exception as e:
            print(f"Ошибка t.me/{ch}:", e)
        time.sleep(0.4)
    return jobs


def send_telegram(job, salary_note):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print("Не заданы TELEGRAM_TOKEN или TELEGRAM_CHAT_ID")
        return
    text = (
        f"💼 <b>{html.escape(job['title'])}</b>\n"
        f"🏢 {html.escape(job['company'])}\n"
        f"📍 {html.escape(job['location'])}\n"
        f"💰 {html.escape(salary_note)}\n"
        f"🔗 {job['url']}"
    )
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    requests.post(
        url,
        data={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML"},
        timeout=15
    )


def run_job_search():
    seen = load_seen()
    all_jobs = []
    for fetcher in (fetch_hh_rss, fetch_trudvsem, fetch_habr, fetch_telegram_channels):
        try:
            found = fetcher()
            print(f"{fetcher.__name__}: получено {len(found)}")
            all_jobs.extend(found)
        except Exception as e:
            print(f"Ошибка {fetcher.__name__}: {e}")

    sent = 0
    for job in all_jobs:
        if sent >= MAX_SEND_PER_RUN:
            break
        jid = job.get("id")
        if not jid or jid in seen:
            continue

        ok, reason = passes_filters(
            job["title"], job["company"], job.get("desc", ""), job.get("remote_ok", False)
        )
        if not ok:
            continue

        s_min, s_max = parse_salary(f"{job['title']} {job.get('desc', '')}")
        if s_min and s_max:
            salary_note = f"от {s_min:,} до {s_max:,} ₽".replace(",", " ")
        elif s_min:
            salary_note = f"от {s_min:,} ₽".replace(",", " ")
        else:
            salary_note = "з/п не указана (уточнять)"

        try:
            send_telegram(job, salary_note)
            seen.add(jid)
            sent += 1
            time.sleep(0.3)
        except Exception as e:
            print("Ошибка отправки:", e)

    save_seen(seen)
    print(f"Отправлено новых вакансий: {sent}")


def background_worker():
    while True:
        try:
            run_job_search()
        except Exception as e:
            print("Ошибка в фоне:", e)
        time.sleep(CHECK_EVERY_HOURS * 3600)


@app.route("/health")
def health():
    return "OK", 200


if __name__ == "__main__":
    threading.Thread(target=background_worker, daemon=True).start()
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)
