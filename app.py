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
SUPERJOB_KEY = os.environ.get("SUPERJOB_API_KEY", "")
GIST_FILENAME = "seen.json"

# Поисковые запросы строго под ваши роли
SEARCH_QUERIES = [
    "бизнес-ассистент удаленно",
    "бизнес координатор удаленно",
    "операционный ассистент удаленно",
    "операционный помощник руководителя удаленно",
    "личный помощник руководителя удаленно",
    "личный ассистент удаленно",
    "помощник руководителя удаленно",
    "ассистент руководителя удаленно",
]

# Белый список ролей (проверяется ТОЛЬКО по заголовку вакансии)
ROLE_TITLE_PHRASES = [
    "бизнес ассистент",
    "бизнес координатор",
    "операционный ассистент",
    "операционный помощник руководителя",
    "операционный помощник директора",
    "операционный помощник ceo",
    "личный помощник руководителя",
    "личный помощник директора",
    "личный помощник ceo",
    "личный помощник",
    "личный ассистент",
    "помощник руководителя",
    "ассистент руководителя",
    "business assistant",
    "business coordinator",
    "operations assistant",
    "operational assistant",
    "executive assistant",
    "personal assistant",
    "assistant to ceo",
]

# Чёрный список по заголовку (нецелевые профессии)
TITLE_BLACKLIST = [
    "бухгалтер", "бухгалтери", "аудит", "аудитор", "налог", "юрист", "юридическ",
    "продаж", "закупк", "снабжен", "логист", "секретар", "делопроизводител",
    "документовед", "аналитик", "финанс", "экономист", "сметчик", "кассир",
    "курьер", "водител", "рекрутер", "кадров", "колл центр", "call центр",
    "диспетчер", "менеджер по работе с клиентами", "менеджер по продажам",
]

# Стоп-слова по графику / языку / продажам
TEXT_STOP_WORDS = [
    "вахта", "2/2", "3/3", "6/1", "сменный график", "работа по выходным",
    "без выходных", "сутки", "английский b2", "английский c1",
    "english b2", "english c1", "свободный английский", "fluent english",
    "холодные звонки", "колл-центр", "call-центр", "сетевой маркетинг",
    "страховой агент",
]

# Признаки личных поручений
ERRAND_PATTERNS = [
    r"личн\w*\s+поручен",
    r"поручен\w*\s+личн",
    r"поручения\s+личного\s+характера",
    r"заказ\w*\s+(?:столик|билет|подар)",
    r"бронирован\w*\s+(?:столик|ресторан|билет|гостиниц)",
    r"забронировать\s+(?:столик|ресторан|билет)",
    r"купить\s+(?:билет|подар|цветы|продукты|лекарств)",
    r"авиабилет",
    r"жд\s*билет",
    r"театральн\w*\s+билет",
    r"столик\w*\s+в\s+ресторан",
    r"ресторан\w*\s+столик",
    r"подарк",
    r"клининг",
    r"уборк",
    r"нян[яию]",
    r"сиделк",
    r"личн\w*\s+водител",
    r"забрать\s+дет",
    r"встретить\s+дет",
    r"отвезти\s+дет",
    r"бытов\w*\s+поручен",
    r"оплат\w*\s+(?:квитанц|коммуналк)",
    r"семейн\w*\s+поручен",
]

MIN_SALARY = 100000
MAX_SEND_PER_RUN = 30
MAX_HH_PER_RUN = 15
CHECK_EVERY_MINUTES = 15

SEEN_FILE = "seen.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
}


def norm_title(t: str) -> str:
    t = t.lower()
    t = re.sub(r'[–—_/]+', ' ', t)
    t = re.sub(r'\s+', ' ', t)
    return t.strip()


def normalize_key(title: str, company: str) -> str:
    s = f"{title} {company}".lower()
    s = re.sub(r'\b(ооо|оао|зао|пао|ао|ип|llc|ltd|inc)\b', '', s)
    s = re.sub(r'\W+', '', s)
    return s


def has_personal_errands(text: str) -> bool:
    t = text.lower()
    # Исключаем отрицания ("без личных поручений")
    t = re.sub(
        r"(?:без|не\s+включа\w*|не\s+входят|не\s+предусмотрен\w*|не\s+требу\w*)[^.!?\n]{0,40}"
        r"(?:личн\w*\s+поручен\w*|поручен\w*\s+личн\w*|личного\s+характера)",
        " ", t
    )
    t = re.sub(r"без\s+(?:заказа|бронирования)\s+(?:столик|билет|ресторан)", " ", t)
    return any(re.search(p, t) for p in ERRAND_PATTERNS)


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
                        res = set()
                        for x in data:
                            s = str(x)
                            if s.startswith("id:") or s.startswith("key:"):
                                res.add(s)
                            else:
                                res.add("id:" + s)
                        print(f"seen.json загружен из Gist: {len(res)} записей")
                        return res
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
    items = sorted(list(seen))[-5000:]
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

    # Вилки без валюты: 100 000 - 150 000
    for m in re.finditer(r'(\d{2,3}[ \d]{3})\s*[-–—]\s*(\d{2,3}[ \d]{3})', t):
        a = int(re.sub(r'\D', '', m.group(1)))
        b = int(re.sub(r'\D', '', m.group(2)))
        for v in (a, b):
            if 30000 <= v <= 1000000:
                nums.append(v)

    # Суммы с суффиксами: 100 000 руб, 100 000 RUR, 120к, 150 тыс, 100 000 ₽
    for m in re.finditer(
        r'(?:от\s+|до\s+)?(\d{2,3}(?:[ \d]{2,4})?|\d{4,6})\s*(к|k|тыс\.?|т\.?\s*р\.?|000|₽|руб\.?|rur|rub)',
        t
    ):
        raw = re.sub(r'\D', '', m.group(1))
        if not raw:
            continue
        val = int(raw)
        suf = m.group(2)
        if suf in ("к", "k", "тыс", "тыс.", "т.р", "т.р.", "т р", "т р.", "000"):
            val *= 1000
        if 30000 <= val <= 1000000:
            nums.append(val)

    # Суммы после "от", "з/п", "зарплата", "оклад"
    for m in re.finditer(r'(?:от|до|з/п|зарплата|оклад)[^\d]{0,10}(\d{2,3}[ \d]{3})', t):
        val = int(re.sub(r'\D', '', m.group(1)))
        if 30000 <= val <= 1000000:
            nums.append(val)

    if not nums:
        return None, None
    return min(nums), max(nums)


def is_remote(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in ("удал", "дистанц", "remote", "из дома", "home office"))


def passes_filters(title: str, company: str, description: str, source_remote_ok=False):
    t_norm = norm_title(title)
    full = f"{title} {company} {description}".lower()

    # 1. Чёрный список по заголовку (бухгалтер, аудит и т.д.)
    if any(bad in t_norm for bad in TITLE_BLACKLIST):
        return False, "чёрный список роли"

    # 2. Строгий белый список ролей только по заголовку
    if not any(role in t_norm for role in ROLE_TITLE_PHRASES):
        return False, "не целевая роль"

    # 3. Стоп-слова по графику/языку/звонкам
    if any(sw in full for sw in TEXT_STOP_WORDS):
        return False, "стоп-слово"

    # 4. Удалёнка
    if not source_remote_ok and not is_remote(full):
        return False, "не удалёнка"

    # 5. Личные поручения
    if has_personal_errands(full):
        return False, "личные поручения"

    # 6. Зарплата: от 100 000 или не указана
    s_min, s_max = parse_salary(full)
    if s_max is not None and s_max < MIN_SALARY:
        return False, f"зп ниже {MIN_SALARY}"

    return True, "OK"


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
                    "search_period": "1",
                    "order_by": "publication_time",
                },
                headers=HEADERS,
                timeout=20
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
                m = re.search(r'/vacancy/(\d+)', link)
                vid = ("hh_" + m.group(1)) if m else ("hh_" + normalize_key(title, company)[-32:])
                jobs.append({
                    "id": vid,
                    "title": title, "company": company,
                    "location": "Россия (удалённо)", "url": link,
                    "desc": desc, "remote_ok": True, "source": "hh"
                })
        except Exception as e:
            print("Ошибка hh RSS:", e)
        time.sleep(0.25)
    return jobs


def fetch_trudvsem():
    jobs = []
    for query in ("бизнес-ассистент", "помощник руководителя", "ассистент руководителя", "личный ассистент", "координатор"):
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
                    "desc": desc, "remote_ok": False, "source": "trudvsem"
                })
        except Exception as e:
            print("Ошибка trudvsem:", e)
        time.sleep(0.25)
    return jobs


def fetch_habr():
    jobs = []
    for q in ("бизнес-ассистент", "помощник руководителя", "ассистент руководителя", "личный ассистент", "бизнес-координатор", "операционный ассистент"):
        try:
            r = requests.get(
                "https://career.habr.com/api/frontend/vacancies",
                params={"q": q, "remote": "true", "type": "all", "page": 1},
                headers={**HEADERS, "Accept": "application/json"}, timeout=15
            )
            if r.status_code != 200:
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
        time.sleep(0.25)
    return jobs


def fetch_telegram_channels():
    channels = ["getmatch_ru", "ru_remote_jobs", "udalenka_rabota"]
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
            for post_id, raw_html in pattern.findall(r.text)[-25:]:
                text = html.unescape(re.sub(r"<[^>]+>", " ", raw_html))
                text = re.sub(r"\s+", " ", text).strip()
                if not text:
                    continue
                # Для Telegram проверяем роль по всему тексту, но в title кладём начало
                if not any(role in text.lower() for role in ROLE_TITLE_PHRASES):
                    continue
                jobs.append({
                    "id": f"tg_{post_id}",
                    "title": text[:100] + ("..." if len(text) > 100 else ""),
                    "company": f"Telegram @{ch}",
                    "location": "Россия (удалённо)",
                    "url": f"https://t.me/{post_id}",
                    "desc": text, "remote_ok": True, "source": "telegram"
                })
        except Exception as e:
            print(f"Ошибка t.me/{ch}:", e)
        time.sleep(0.25)
    return jobs


def fetch_superjob():
    if not SUPERJOB_KEY:
        print("SUPERJOB_API_KEY не задан — пропускаем SuperJob")
        return []
    jobs = []
    headers = {"X-Api-App-Id": SUPERJOB_KEY}
    for query in ("бизнес-ассистент", "помощник руководителя", "личный ассистент", "операционный ассистент", "бизнес-координатор"):
        try:
            r = requests.get(
                "https://api.superjob.ru/2.0/vacancies/",
                headers=headers,
                params={"keyword": query, "count": 20},
                timeout=20
            )
            if r.status_code != 200:
                print("SuperJob status:", r.status_code)
                continue
            for v in r.json().get("objects", []):
                title = html.unescape(v.get("profession", ""))
                company = html.unescape(v.get("firm_name", ""))
                link = v.get("link", "")
                desc = html.unescape(v.get("candidat", "") or "")
                jobs.append({
                    "id": "sj_" + str(v.get("id", "")),
                    "title": title, "company": company,
                    "location": "Россия (удалённо)", "url": link,
                    "desc": desc, "remote_ok": False, "source": "superjob"
                })
        except Exception as e:
            print("Ошибка SuperJob:", e)
        time.sleep(0.25)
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
    r = requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        data={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML"},
        timeout=15
    )
    if r.status_code != 200:
        print("Telegram error:", r.status_code, r.text[:200])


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
        ("superjob", fetch_superjob()),
    ]
    for name, found in sources:
        print(f"Источник {name}: получено {len(found)}")

    all_jobs = interleave([lst for _, lst in sources])

    sent = 0
    sent_hh = 0

    for job in all_jobs:
        if sent >= MAX_SEND_PER_RUN:
            break
        if job.get("source") == "hh" and sent_hh >= MAX_HH_PER_RUN:
            continue

        jid = str(job.get("id", ""))
        key = normalize_key(job.get("title", ""), job.get("company", ""))
        id_marker = f"id:{jid}"
        key_marker = f"key:{key}"

        if not jid or id_marker in seen or key_marker in seen:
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
            seen.add(id_marker)
            seen.add(key_marker)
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
        time.sleep(CHECK_EVERY_MINUTES * 60)


if __name__ == "__main__":
    threading.Thread(target=background_worker, daemon=True).start()
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)
