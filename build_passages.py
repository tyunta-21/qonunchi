#!/usr/bin/env python3
"""Индекс отрывков длинных документов: data/passages.db рядом с laws.db.

  python build_passages.py data/laws.db

Многие постановления и указы хранятся в laws.db одним куском на 20–500 тыс. знаков (документ вместе с
утверждённым положением). Поиск FTS по такому куску почти ничего не находит (bm25 штрафует длину), а модель
видит только первые MAX_CTX_CHARS знаков. Здесь каждый кусок длиннее LONG делится на отрывки по абзацам
(~PASSAGE знаков); документы о внесении изменений пропускаются (в них обрывки чужих текстов). В passages.db хранятся только границы отрывков и полнотекстовый индекс, сам текст берётся
из laws.db. Без этого файла сайт работает как раньше. На Mac сборка занимает несколько минут.
"""
import os, sqlite3, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app.textnorm import norm  # noqa: E402  тот же вид текста, что в art_fts: без апострофов (roʻyxat -> royxat)

LONG = 6000       # куски длиннее этого делятся на отрывки
PASSAGE = 1000    # примерный размер отрывка, знаков
FORMAT = "2"      # 2: текст в индексе без апострофов, как в art_fts (в 1 слова roʻyxat, maʼlumot не находились)


def split(text, size=PASSAGE):
    """Границы отрывков [(start, end)] по абзацам; длинный абзац режется по предложениям."""
    out, start, pos = [], 0, 0
    for para in text.split("\n"):
        end = pos + len(para)
        if end - start >= size:
            if end - start > 2 * size:          # слишком длинный абзац: режем по ". "
                cut = start
                while end - cut > 2 * size:
                    i = text.find(". ", cut + size, end)
                    if i < 0:
                        break
                    out.append((cut, i + 1)); cut = i + 2
                start = cut
            out.append((start, end)); start = end + 1
        pos = end + 1
    if start < len(text) and text[start:].strip():
        out.append((start, len(text)))
    return out


def main(db_path):
    out_path = os.path.join(os.path.dirname(os.path.abspath(db_path)), "passages.db")
    tmp = out_path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    dst = sqlite3.connect(tmp)
    dst.executescript("""
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE passages(id INTEGER PRIMARY KEY, art_id INTEGER, lang TEXT, start INTEGER, end INTEGER);
        CREATE VIRTUAL TABLE pas_fts USING fts5(text, title, content='', tokenize='unicode61 remove_diacritics 2');
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
    """)
    dst.execute("INSERT INTO meta VALUES ('format', ?)", (FORMAT,))
    t0, n_art, n_pas = time.time(), 0, 0
    rows = src.execute("SELECT a.id, a.lang, a.text, d.title FROM articles a JOIN docs d ON d.key=a.key AND d.lang=a.lang "
                       "WHERE d.active=1 AND NOT d.amending AND d.title NOT LIKE '%oʻzgartish%' AND length(a.text)>?", (LONG,))
    for aid, lang, text, title in rows:
        n_art += 1
        for s, e in split(text):
            n_pas += 1
            dst.execute("INSERT INTO passages VALUES (?,?,?,?,?)", (n_pas, aid, lang, s, e))
            dst.execute("INSERT INTO pas_fts(rowid, text, title) VALUES (?,?,?)", (n_pas, norm(text[s:e]), norm(title or "")))
        if n_art % 500 == 0:
            dst.commit(); print(f"  {n_art} кусков, {n_pas} отрывков, {time.time() - t0:.0f} с", flush=True)
    dst.execute("CREATE INDEX pas_art ON passages(art_id)")
    dst.execute("INSERT INTO pas_fts(pas_fts) VALUES('optimize')")
    dst.commit(); dst.close()
    os.replace(tmp, out_path)
    print(f"готово: {n_art} длинных кусков, {n_pas} отрывков, {time.time() - t0:.0f} с -> {out_path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "data", "laws.db"))
