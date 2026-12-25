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

@app.route("/")
def index():
    return "OK", 200

@app.route("/health")
def health():
    return "OK", 200

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
GIST_ID = os.environ.get("GIST_ID", "")
GIST_FILENAME = "seen.json"

SEARCH_QUERIES = [
    "бизнес-ассистент удаленно",
    "помощник руководителя удаленно",
    "бизнес-координатор удаленно",
    "координатор проектов удаленно",
    "администратор проектов удаленно",
    "операционный менеджер удаленно",
    "операционный ассистент удаленно",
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

ROLE_KEYWORDS = [
    "бизнес-ассистент", "бизнес ассистент", "бизнес-координатор", "бизнес координатор",
    "помощник руководителя", "ассистент руководителя", "ассистент ceo", "executive assistant",
    "координатор проектов", "руководитель проектов", "администратор проектов", "project administrator",
    "операционный менеджер", "операционный ассистент",
    "аналитик отчетности", "аналитик отчётности",
    "специалист по автоматизации", "автоматизация бизнес-процессов", "автоматизация процессов",
    "финансовый ассистент", "специалист по сверкам", "сверка взаиморасчетов", "сверка взаиморасчётов", "сверки",
    "менеджер по закупкам", "специалист по закупкам", "менеджер по снабжению", "специалист по снабжению",
    "секретарь", "секретарь-референт", "документовед",
    "делопроизводитель", "специалист по документообороту",
    "специалист по работе с таблицами", "работа с таблицами", "оператор excel",
    "excel", "google sheets", "google таблицы",
    "координатор", "ассистент", "офис-менеджер", "административный менеджер"
]

STOP_WORDS = [
    "личные поручения", "личного характера", "заказ билетов", "бронирование ресторан",
    "ресторан", "подарк", "клининг", "уборк", "личный водитель", "няня", "сиделка",
    "семьи", "личных дел", "курьер", "водитель", "продавец", "кассир", "промоутер",
    "колл-центр", "call-центр", "холодные звонки", "сетевой маркетинг", "страховой агент",
    "вахта", "2/2", "3/3", "6/1", "сменный график", "работа по выходным", "без выходных",
    "сутки", "английский b2", "английский c1", "english b2", "english c1",
    "свободный английский", "fluent english",
    "бизнес-аналитик", "бизнес аналитик", "системный аналитик", "data analyst",
    "аналитик данных", "программист", "разработчик", "тестировщик", "devops",
    "python-разработчик", "верстальщик"
]

MIN_SALARY = 100000
MAX_SEND_PER_RUN = 15
MAX_HH_PER_RUN = 6
CHECK_EVERY_HOURS = 4

SEEN_FILE = "seen.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
}


def load_seen():
    if GITHUB_TOKEN and GIST_ID:
        try:
            r = requests.get(
                f"https://api.github.com/gists/{GIST_ID}",
                headers={
                    "Authorization": f"Bearer {GITHUB_TOKEN}",
                    "Accept": "application/vnd.github+json",
                },
                timeout=15,
            )
            if r.status_code == 200:
                files = r.json().get("files", {})
                f = files.get(GIST_FILENAME)
                if f and "content" in f:
                    data = json.loads(f["content"])
                    if isinstance(data, list):
                        print(f"seen.json загружен из Gist: {len(data)} записей")
                        return set(str(x) for x in data)
            else:
                print("Gist load status:", r.status_code, r.text[:200])
        except Exception as e:
            print("Ошибка загрузки seen из Gist:", e)

    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, encoding="utf-8") as f:
                return set(str(x) for x in json.load(f))
        except Exception:
            return set()
    return set()


def save_seen(seen):
    items = sorted(list(seen))[-3000:]
    if GITHUB_TOKEN and GIST_ID:
        try:
            content = json.dumps(items, ensure_ascii=False)
            r = requests.patch(
                f"https://api.github.com/gists/{GIST_ID}",
                headers={
                    "Authorization": f"Bearer {GITHUB_TOKEN}",
                    "Accept": "application/vnd.github+json",
                },
                json={"files": {GIST_FILENAME: {"content": content}}},
                timeout=15,
            )
            if r.status_code in (200, 201):
                print(f"seen.json сохранён в Gist ({len(items)} записей)")
                return
            else:
                print("Gist save status:", r.status_code, r.text[:200])
        except Exception as e:
            print("Ошибка сохранения seen в Gist:", e)

    try:
        with open(SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump(items, f)
    except Exception as e:
        print("Ошибка сохранения seen.json:", e)


def parse_salary(text: str):
    t = text.lower().replace("\u00a0", " ")
    nums = []
    for m in re.finditer(r'(\d{2,3}(?:[ \d]{1,4}\d)?)\s*(к|k|тыс|000|₽|руб|т\.р)', t):
        raw = re.sub(r'\D', '', m.group(1))
        if not raw:
            continue
        val = int(raw)
        suffix = m.group(2)
        if suffix in ("к", "k", "тыс", "т.р"):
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
    if any(sw in full for sw in STOP_WORDS):
        return False, "стоп-слово"
    if not source_remote_ok and not is_remote(full):
        return False, "не удалёнка"
    if not any(kw in full for kw in ROLE_KEYWORDS):
        return False, "не по роли"
    s_min, s_max = parse_salary(full)
    if s_max is not None and s_max < MIN_SALARY:
        return False, f"зп ниже {MIN_SALARY}"
    return True, "OK"


def normalize_key(title: str, company: str) -> str:
    return re.sub(r'\W+', '', (title + company).lower())


def fetch_hh_rss():
    jobs = []
    for q in SEARCH_QUERIES:
        try:
            r = requests.get(
                "https://hh.ru/search/vacancy/rss",
                params={"text": q, "area": "113", "schedule": "remote", "search_period": "3"},
                headers=HEADERS, timeout=20
            )
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.content)
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                desc = html.unescape(re.sub(r"<[^>]+>", " ", item.findtext("description") or ""))
                parts = title.split(" — ")
                company = parts[-1] if len(parts) >= 2 else "hh.ru"
                jobs.append({
                    "id": "hh_" + re.sub(r'\W+', '', link)[-40:],
                    "title": title, "company": company,
                    "location": "Россия (удалённо)", "url": link,
                    "desc": desc, "remote_ok": True, "source": "hh"
                })
        except Exception as e:
            print("Ошибка hh RSS:", e)
        time.sleep(0.3)
    return jobs


def fetch_trudvsem():
    jobs = []
    for query in ("удаленно", "дистанционно", "секретарь", "делопроизводитель", "отчетность"):
        try:
            r = requests.get(
                "https://opendata.trudvsem.ru/api/v1/vacancies",
                params={"text": query, "limit": 30},
                headers=HEADERS, timeout=20
            )
            if r.status_code != 200:
                continue
            for item in r.json().get("results", {}).get("vacancies", []):
                v = item.get("vacancy", {})
                title = v.get("job-name", "")
                company = (v.get("company") or {}).get("name", "")
                region = (v.get("region") or {}).get("name", "Россия")
                sal = ""
                if v.get("salary_min"):
                    sal += f" от {v.get('salary_min')}"
                if v.get("salary_max"):
                    sal += f" до {v.get('salary_max')}"
                desc = f"{v.get('schedule', '')} {v.get('duty', '')} {v.get('requirements', '')} {sal}"
                jobs.append({
                    "id": "trud_" + str(v.get("id", "")),
                    "title": title, "company": company,
                    "location": f"{region} (удалённо)", "url": v.get("vac_url", ""),
                    "desc": desc, "remote_ok": True, "source": "trudvsem"
                })
        except Exception as e:
            print("Ошибка trudvsem:", e)
        time.sleep(0.3)
    return jobs


def fetch_habr():
    jobs = []
    for q in ("ассистент", "секретарь", "делопроизводитель", "координатор", "закупки", "excel", "отчетность", "документооборот", "финансовый ассистент"):
        try:
            r = requests.get(
                "https://career.habr.com/api/frontend/vacancies",
                params={"q": q, "remote": "true", "type": "all", "page": 1},
                headers={**HEADERS, "Accept": "application/json"}, timeout=15
            )
            if r.status_code != 200:
                print("habr status:", r.status_code, q)
                continue
            data = r.json()
            for v in (data.get("list", []) if isinstance(data, dict) else []):
                if not v.get("remote", True):
                    continue
                comp = v.get("company") or {}
                company = comp.get("name", "") if isinstance(comp, dict) else str(comp)
                href = v.get("href") or f"/vacancies/{v.get('id', '')}"
                jobs.append({
                    "id": "habr_" + str(v.get("id", "")),
                    "title": v.get("title", ""), "company": company,
                    "location": "Россия (удалённо)", "url": "https://career.habr.com" + href,
                    "desc": v.get("description", "") or "", "remote_ok": True, "source": "habr"
                })
        except Exception as e:
            print("Ошибка habr:", e)
        time.sleep(0.3)
    return jobs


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
                text = html.unescape(re.sub(r"<[^>]+>", " ", raw_html))
                text = re.sub(r"\s+", " ", text).strip()
                if not text:
                    continue
                jobs.append({
                    "id": f"tg_{post_id}", "title": text[:80] + ("..." if len(text) > 80 else ""),
                    "company": f"Telegram @{ch}", "location": "Россия (удалённо)",
                    "url": f"https://t.me/{post_id}", "desc": text, "remote_ok": True, "source": "telegram"
                })
        except Exception as e:
            print(f"Ошибка t.me/{ch}:", e)
        time.sleep(0.3)
    return jobs


def send_telegram(job, salary_note):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    text = (
        f"💼 <b>{html.escape(job['title'])}</b>\n"
        f"🏢 {html.escape(job['company'])}\n"
        f"📍 {html.escape(job['location'])}\n"
        f"💰 {html.escape(salary_note)}\n"
        f"🌐 Источник: {job.get('source', '')}\n"
        f"🔗 {job['url']}"
    )
    requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        data={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML"},
        timeout=15
    )


def interleave(lists):
    out = []
    max_len = max((len(lst) for lst in lists), default=0)
    for i in range(max_len):
        for lst in lists:
            if i < len(lst):
                out.append(lst[i])
    return out


def run_job_search():
    seen = load_seen()
    sources = [
        ("hh", fetch_hh_rss()),
        ("trudvsem", fetch_trudvsem()),
        ("habr", fetch_habr()),
        ("telegram", fetch_telegram_channels()),
    ]
    for name, found in sources:
        print(f"Источник {name}: получено {len(found)}")

    all_jobs = interleave([lst for _, lst in sources])

    sent = 0
    sent_hh = 0
    batch_seen_ids = set()
    batch_seen_keys = set()

    for job in all_jobs:
        if sent >= MAX_SEND_PER_RUN:
            break
        if job.get("source") == "hh" and sent_hh >= MAX_HH_PER_RUN:
            continue

        jid = str(job.get("id", ""))
        key = normalize_key(job.get("title", ""), job.get("company", ""))

        if not jid or jid in seen or jid in batch_seen_ids:
            continue
        if key in batch_seen_keys:
            continue

        ok, reason = passes_filters(job["title"], job["company"], job.get("desc", ""), job.get("remote_ok", False))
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
            batch_seen_ids.add(jid)
            batch_seen_keys.add(key)
            sent += 1
            if job.get("source") == "hh":
                sent_hh += 1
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


if __name__ == "__main__":
    threading.Thread(target=background_worker, daemon=True).start()
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)
