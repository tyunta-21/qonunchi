#!/usr/bin/env python3
"""Скачиватель законов с lex.uz (рус + узб латиница), с разбиением на статьи.
Использование:
  python3 lexuz.py list   OUT_DIR           # собрать список документов
  python3 lexuz.py fetch  OUT_DIR RAW_DIR   # скачать и разобрать (можно перезапускать)
  python3 lexuz.py reparse OUT_DIR RAW_DIR  # заново разобрать уже скачанное (докачает недостающее)
"""
import sys, os, re, json, time, gzip, html as H
import requests

BASE = 'https://lex.uz'
DELAY = 1.5  # секунд между запросами (вежливо к сайту)
FORMS = {4131: 'Конституция', 3964: 'Кодекс', 3968: 'Закон'}
LAW_FORMS = dict(FORMS)
UZ_ONLY = os.environ.get('LEX_UZ_ONLY') == '1'
if os.environ.get('LEX_FORMS') == 'acts':
    FORMS = {3973: 'Указ', 3972: 'Постановление'}
elif os.environ.get('LEX_FORMS') == 'rest':
    FORMS = None  # все виды документов, кроме уже скачанных законов

def all_forms():
    h = req('GET', f'{BASE}/ru/search/nat?lang=3')
    fs = {}
    for fid, name in re.findall(r'<option value="&fform_id=(\d+)">([^<]*?) \(\d+\)</option>', h):
        if int(fid) not in LAW_FORMS: fs[int(fid)] = H.unescape(name)
    return fs

S = requests.Session()
S.headers['User-Agent'] = 'Mozilla/5.0 (compatible; ai-yurist-research-bot)'
_last = [0.0]

def req(method, url, **kw):
    """Вежливый запрос: 404 считаем окончательным отсутствием страницы,
    сетевые/серверные ошибки повторяем с паузами 5, 10, 20... секунд."""
    last_error = None
    for attempt in range(6):
        wait = DELAY - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            r = S.request(method, url, timeout=60, **kw)
            if r.status_code == 200:
                return r.text
            if r.status_code == 404:
                return None
            last_error = f"HTTP {r.status_code}"
            print(last_error, url, flush=True)
        except Exception as e:
            last_error = repr(e)
            print("ERR", last_error, url, flush=True)
        if attempt < 5:
            time.sleep(5 * (2 ** attempt))
    raise RuntimeError(f"Не удалось получить {url}: {last_error}")

# ---------- список ----------
def _atomic_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def _hidden_fields(page_html):
    fields = {}
    for tag in re.findall(r"<input\b[^>]*>", page_html, re.I | re.S):
        nm = re.search(r'\bname=["\']([^"\']+)["\']', tag, re.I)
        val = re.search(r'\bvalue=["\'](.*?)["\']', tag, re.I | re.S)
        if nm and val:
            fields[nm.group(1)] = H.unescape(val.group(1))
    return fields


def list_docs(out):
    os.makedirs(out, exist_ok=True)
    part = os.path.join(out, "documents_list.partial.json")
    state = {"done_forms": [], "docs": [], "current_form": None,
             "current_page": 1, "current_page_html": None}
    if os.path.exists(part):
        with open(part, encoding="utf-8") as f:
            old = json.load(f)
        state.update(old)
    docs = {int(d["id"]): d for d in state.get("docs", [])}
    done_forms = set(map(int, state.get("done_forms", [])))
    forms = FORMS if FORMS is not None else all_forms()
    print("Видов документов:", len(forms), "уже завершено:", len(done_forms), flush=True)

    def checkpoint(current_form=None, current_page=1, page_html=None):
        state.update(done_forms=sorted(done_forms), docs=list(docs.values()),
                     current_form=current_form, current_page=current_page,
                     current_page_html=page_html)
        _atomic_json(part, state)

    for fid, fname in forms.items():
        fid = int(fid)
        if fid in done_forms:
            continue
        resume = state.get("current_form") == fid and state.get("current_page_html")
        if resume:
            h = state["current_page_html"]
            page = int(state.get("current_page") or 1)
            print(f"Продолжаю {fname} со страницы {page}", flush=True)
        else:
            u = f"{BASE}/ru/search/nat?lang=3&fform_id={fid}"
            h = req("GET", u)
            page = 1
            if not h:
                raise RuntimeError(f"Нет страницы списка для вида {fid}: {fname}")
        u = f"{BASE}/ru/search/nat?lang=3&fform_id={fid}"
        previous_ids = None
        while True:
            for m in re.finditer(r'href="/ru/docs/(-?\d+)"[^>]*>(.*?)</a>', h, re.S | re.I):
                doc_id = abs(int(m.group(1)))
                title = H.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
                if title and doc_id not in docs:
                    docs[doc_id] = {"id": doc_id, "form": fname, "title_list": title}
            ids = [abs(int(x)) for x in re.findall(r'href="/ru/docs/(-?\d+)"', h, re.I)]
            try:
                total_m = re.search(r'найдено\s*[:：]?\s*([\d\s]+)', h, re.I)
                total = int(re.sub(r"\s+", "", total_m.group(1))) if total_m else None
            except Exception:
                total = None
            count = sum(1 for d in docs.values() if d["form"] == fname)
            print(fname, "страница", page, "собрано", count,
                  (f"из {total}" if total is not None else ""), flush=True)
            checkpoint(fid, page, h)

            has_next = "ucFoundActsControl$LinkButton1" in h
            if not has_next or (total is not None and count >= total):
                break
            if previous_ids is not None and ids == previous_ids:
                raise RuntimeError(f"Пагинация не изменила выдачу для {fname}, страница {page}")
            previous_ids = ids
            fields = _hidden_fields(h)
            fields["__EVENTTARGET"] = "ucFoundActsControl$LinkButton1"
            fields["__EVENTARGUMENT"] = ""
            h2 = req("POST", u, data=fields)
            if not h2:
                raise RuntimeError(f"Пустой ответ postback для {fname}, страница {page + 1}")
            h = h2
            page += 1
            checkpoint(fid, page, h)
            if page > 3000:
                raise RuntimeError(f"Слишком много страниц для {fname}; остановка для проверки")

        done_forms.add(fid)
        checkpoint(None, 1, None)

    result = sorted(docs.values(), key=lambda d: d["id"])
    _atomic_json(os.path.join(out, "documents_list.json"), result)
    checkpoint(None, 1, None)
    print("Всего документов:", len(result), flush=True)

# ---------- разбор ----------
ELEM_RE = re.compile(r'<div class="([A-Z_]+)(?: lx_elem| lx_no_select)?"[^>]*>')
ART_RE = re.compile(r'^\s*(?:Статья\s+([\d\^\-–.]+)|([\d\^\-–]+)\s*-\s*modda|([\d\^\-–]+)\s*-\s*модда)', re.I)

def clean(fragment):
    s = re.sub(r'<span onclick=[^>]*>.*?</span>', '', fragment, flags=re.S)
    s = re.sub(r'<sup[^>]*>(.*?)</sup>', r'^\1', s, flags=re.S)
    s = re.sub(r'<br\s*/?>', '\n', s)
    s = re.sub(r'<[^>]+>', '', s)
    s = H.unescape(s).replace('\xa0', ' ')
    return re.sub(r'[ \t]+', ' ', s).strip()

def parse(h, doc_id, lang, url):
    tm = re.search(r'<title>(.*?)</title>', h, re.S | re.I)
    title = H.unescape(tm.group(1) if tm else '').replace('\xa0', ' ').strip()
    if not title:
        title = f"Lex.uz hujjati {doc_id}"
    meta = {'doc_id': doc_id, 'lang': lang, 'url': url, 'page_title': title}
    m = re.match(r'\s*(?:(.*?)\s+)?(\d\d\.\d\d\.\d{4})\.\s*(.*)', title)
    if m:
        meta['number'] = (m.group(1) or '').strip(); meta['date'] = m.group(2); meta['title'] = m.group(3).strip()
    else:
        meta['title'] = title
    m = re.search(r'Дата вступления в силу\s*</[^>]+>\s*(?:<[^>]+>\s*)*(\d\d\.\d\d\.\d{4})', h)
    if m: meta['effective_date'] = m.group(1)
    w = re.search(r'<div class="act_warning">(.*?)</div>', h, re.S)
    meta['status_warning'] = clean(w.group(1)) if w else None
    meta['active'] = not w
    meta['amending_act'] = bool(re.search(r'внесении изменени|внесении дополнени|o[ʻ‘\']zgartirish|ўзгартириш|qo[ʻ‘\']shimcha(?:lar)? kiritish|қўшимча(?:лар)? киритиш', meta['title'], re.I))
    alt = dict((t, u) for u, t in re.findall(r"openUrl\('([^']*)'\)\" title=\"([^\"]*)\"", h))
    meta['ru_url'] = alt.get('На русском'); 
    # элементы текста
    parts = []
    body_start = h.find('docBody__content')
    pos = [(m.start(), m.group(1)) for m in ELEM_RE.finditer(h, body_start)]
    for k, (st, cls) in enumerate(pos):
        if cls not in ('ACT_TEXT', 'CLAUSE_DEFAULT', 'TEXT_HEADER_DEFAULT', 'ACT_TITLE', 'ACT_FORM', 'TEXT_CENTER', 'TEXT_BOLD_CENTER', 'COMMENT', 'PUBLICATION_ORIGIN', 'CHANGES_ORIGINS', 'BY_DEFAULT'):
            continue
        if k + 1 < len(pos):
            en = pos[k + 1][0]
        else:
            en = h.find('</main', st)
            if en < 0:
                en = len(h)
        frag = h[st:en]
        # В Lex.uz текст элемента лежит в <div name="-123" id="-123">, id — якорь для ссылки на статью.
        m = re.search(r'<div name="-?\d+" id="(-?\d+)">(.*)', frag, re.S)
        eid, inner = (m.group(1), m.group(2)) if m else (None, frag)
        t = clean(inner)
        if t: parts.append((cls, eid, t))
    # статьи
    articles, cur, chapter, preamble = [], None, [], []
    for cls, eid, t in parts:
        if cls == 'TEXT_HEADER_DEFAULT':
            chapter = [t] if re.match(r'(раздел|bo[ʻ‘]lim|бўлим|.*BO[ʻ‘]LIM|.*РАЗДЕЛ|.*БЎЛИМ)', t, re.I) else (chapter[:1] + [t] if chapter else [t])
            continue
        am = ART_RE.match(t) if (cls == 'CLAUSE_DEFAULT' or (cls == 'ACT_TEXT' and len(t) < 600)) else None
        if am:
            if cur: articles.append(cur)
            num = next(g for g in am.groups() if g).strip('.').replace('–', '-')
            cur = {'article': num, 'heading': t, 'chapter': ' / '.join(chapter), 'anchor': eid, 'text': []}
            continue
        if cls in ('COMMENT',):
            if cur: cur['text'].append(('[Izoh: ' if lang == 'uz' else '[Примечание: ') + t + ']')
            continue
        if cls in ('PUBLICATION_ORIGIN', 'CHANGES_ORIGINS'):
            continue
        if cur: cur['text'].append(t)
        else: preamble.append(t)
    if cur: articles.append(cur)
    txt = ' '.join(t for _, _, t in parts)
    cy = len(re.findall('[а-яёўқғҳА-ЯЁЎҚҒҲ]', txt)); la = len(re.findall('[a-zA-Z]', txt))
    meta['script'] = 'cyrl' if cy > la else 'latn'
    meta['text_chars'] = len(txt)
    out = []
    if preamble:
        out.append({'article': None, 'heading': 'Преамбула / общий текст' if lang == 'ru' else 'Kirish / umumiy matn', 'chapter': '', 'anchor': None, 'text': preamble})
    out += articles
    for a in out:
        a['text'] = '\n'.join(a['text'])
        a['url'] = url + ('#' + a['anchor'] if a['anchor'] else '')
    return meta, out

# ---------- скачивание ----------
def save(fn, obj):
    tmp = fn + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, fn)


def fetch(out, raw):
    list_path = os.path.join(out, "documents_list.json")
    docs = json.load(open(list_path, encoding="utf-8"))
    os.makedirs(raw, exist_ok=True)
    os.makedirs(os.path.join(out, "docs", "uz"), exist_ok=True)
    if not UZ_ONLY:
        os.makedirs(os.path.join(out, "docs", "ru"), exist_ok=True)

    def get_raw(path):
        fn = os.path.join(raw, path.strip("/").replace("/", "_") + ".html.gz")
        if os.path.exists(fn):
            try:
                return gzip.open(fn, "rt", encoding="utf-8").read()
            except Exception:
                os.remove(fn)
        h = req("GET", BASE + path)
        if h:
            with gzip.open(fn, "wt", encoding="utf-8") as f:
                f.write(h)
        return h

    ok = skipped = missing = failed = 0
    errors_path = os.path.join(out, "fetch_errors.jsonl")
    progress_path = os.path.join(out, "fetch_progress.json")
    total = len(docs)
    for n, d in enumerate(docs, 1):
        i = int(d["id"])
        fu = os.path.join(out, "docs", "uz", f"{i}.json")
        fr = os.path.join(out, "docs", "ru", f"{i}.json")
        miss = fu + ".missing"
        if not REPARSE and (os.path.exists(miss) or os.path.exists(fu)):
            skipped += 1
            continue
        try:
            latin_path = f"/ru/docs/-{i}"
            h = get_raw(latin_path)
            chosen_url = BASE + f"/uz/docs/-{i}"
            meta = arts = None

            if h:
                meta, arts = parse(h, i, "uz", chosen_url)

            # Если латинская версия отсутствует или практически пустая,
            # пробуем страницу с кириллическим текстом.
            if not h or not arts or meta.get("text_chars", 0) < 300:
                hc = get_raw(f"/ru/docs/{i}")
                if hc:
                    mc, ac = parse(hc, i, "uz", BASE + f"/ru/docs/{i}")
                    if meta is None or mc.get("text_chars", 0) > meta.get("text_chars", 0):
                        meta, arts = mc, ac

            if meta is None or not arts or meta.get("text_chars", 0) == 0:
                # Оба варианта дали 404/пустой текст. Фиксируем, чтобы не повторять бесконечно.
                open(miss, "w").close()
                missing += 1
                print(f"[{n}/{total}] ПРОПУСК {i}: нет текста в обеих версиях", flush=True)
                continue

            meta["form"] = d.get("form", "")
            ru_url = meta.pop("ru_url", None)
            save(fu, {"meta": meta, "articles": arts})

            if UZ_ONLY:
                os.makedirs(os.path.dirname(fr), exist_ok=True)
                open(fr + ".missing", "w").close()
            elif ru_url:
                rid_m = re.search(r"/(-?\d+)(?:$|[?#])", ru_url)
                if rid_m:
                    rid = abs(int(rid_m.group(1)))
                    hr = get_raw(f"/ru/docs/{rid}")
                    if hr:
                        m2, a2 = parse(hr, rid, "ru", BASE + f"/ru/docs/{rid}")
                        m2.pop("ru_url", None)
                        m2.update(form=d.get("form", ""), uz_doc_id=i)
                        save(fr, {"meta": m2, "articles": a2})
                    else:
                        open(fr + ".missing", "w").close()
                else:
                    open(fr + ".missing", "w").close()
            else:
                open(fr + ".missing", "w").close()

            ok += 1
            print(f"[{n}/{total}] {d.get('form','')} {i}: статей={len(arts)} script={meta.get('script')}", flush=True)
        except Exception as e:
            failed += 1
            line = json.dumps({"id": i, "form": d.get("form"), "error": repr(e)}, ensure_ascii=False)
            with open(errors_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            print("ОШИБКА", i, repr(e), flush=True)

        if n % 25 == 0 or n == total:
            _atomic_json(progress_path, {"processed": n, "total": total, "saved": ok,
                                        "skipped": skipped, "missing": missing, "failed": failed})
    print(f"ИТОГ: новых={ok}, уже было={skipped}, без текста={missing}, ошибок={failed}", flush=True)
    # Ненулевой код заставит start_download.sh повторить неудачные документы.
    if failed:
        raise RuntimeError(f"{failed} документов не скачались; повторите запуск, прогресс сохранён")

REPARSE = False
if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'reparse': REPARSE = True; cmd = 'fetch'
    if cmd == 'list': list_docs(sys.argv[2])
    elif cmd == 'fetch': fetch(sys.argv[2], sys.argv[3])
