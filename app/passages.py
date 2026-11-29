"""Поиск по отрывкам длинных документов (data/passages.db, см. build_passages.py).

Длинный кусок (постановление вместе с положением) делится на отрывки ~1000 знаков. Поиск находит лучший отрывок,
а модель получает его вместе с соседними абзацами. Если passages.db нет, search() возвращает пустой список.
"""
import os, sqlite3, threading
from . import db
from .textnorm import fts_query

PATH = os.environ.get("PASSAGES_DB", os.path.join(os.path.dirname(db.DB_PATH), "passages.db"))
SPAN = 2200          # сколько знаков отдаём модели: найденный отрывок и соседние абзацы
_local = threading.local()


def _conn():
    c = getattr(_local, "c", None)
    if c is None and os.path.exists(PATH):
        c = sqlite3.connect(f"file:{PATH}?mode=ro", uri=True, check_same_thread=False)
        _local.c = c
    return c


def available():
    return _conn() is not None


def search(q, lang, limit=20):
    """[(article_id, start, end, score)] лучших отрывков; не больше одного на кусок; score > 0, больше = лучше."""
    c, fq = _conn(), fts_query(q)
    if c is None or not fq:
        return []
    rows = c.execute("SELECT p.art_id, p.start, p.end, bm25(pas_fts, 1.0, 1.5) s FROM pas_fts "
                     "JOIN passages p ON p.id=pas_fts.rowid WHERE pas_fts MATCH ? AND p.lang=? ORDER BY s LIMIT ?",
                     (fq, lang, limit * 3)).fetchall()
    out, seen = [], set()
    for aid, s, e, sc in rows:
        if aid in seen:
            continue
        seen.add(aid); out.append((aid, s, e, -sc))
        if len(out) >= limit:
            break
    return out


def window(text, start, end, span=SPAN):
    """Отрывок [start, end) с соседними абзацами до span знаков, по границам строк."""
    extra = max(0, span - (end - start))
    a = max(0, start - extra // 3)
    b = min(len(text), end + extra - (start - a))
    if a > 0:
        i = text.find("\n", a, start)
        a = i + 1 if i >= 0 else a
    if b < len(text):
        i = text.rfind("\n", end, b)
        b = i if i >= 0 else b
    return ("… " if a > 0 else "") + text[a:b].strip() + (" …" if b < len(text) else "")
