#!/usr/bin/env python3
"""Автопроверка ОТВЕТОВ (нужен ключ ИИ в .env): прогоняет вопросы через тот же конвейер, что и API, без сервера.

  python eval/answer_eval.py eval/lex100_answers.csv [--out eval/runs/answers.csv] [--limit 20]

Что считается автоматически (без судьи-человека):
  cite      — у ответа есть ссылки [n] (если это не отказ);
  doc_ok    — хотя бы одна ссылка ведёт в правильный документ из разметки (gold);
  art_ok    — хотя бы одна ссылка ведёт в правильную статью;
  meta_ok   — на вопрос о законе целиком (overview=1) в ответе есть номер и год документа;
  refuse_ok — на вопрос-ловушку (expect=no_answer) бот отказался;
  false_no  — бот отказался, хотя ответ в базе есть (expect=answer);
  leak      — в тексте ответа служебные слова «kontekst/context».
Таблица с ответами пишется в --out, её удобно просмотреть глазами. Колонка contexts (JSON: найденные куски с текстом,
по которым писался ответ) нужна для метрик faithfulness / relevancy / context precision: judge_eval.py --rag.

--resume: продолжить с места остановки. Готовые ответы из --out не переспрашиваются, сбойные в файл не попадают и
задаются снова. Код выхода: 0 — есть все ответы, 3 — остались вопросы.
"""
import argparse, csv, fcntl, json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import rag_api, llm  # noqa: E402

COLS = ["id", "question", "no_answer", "answer", "cited", "doc_ok", "art_ok", "meta_ok", "expect", "contexts"]
MAX_FAILS = 5      # сбоев подряд при --resume: кончились деньги, лимит или интернет


def read_done(path):
    """Готовые строки прошлого запуска; оборванная последняя строка отбрасывается (вопрос зададим снова)."""
    if not os.path.exists(path):
        return []
    csv.field_size_limit(sys.maxsize)
    done = []
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            try:
                json.loads(r["contexts"])
            except (KeyError, TypeError, ValueError):
                continue
            done.append(r)
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("testset"); ap.add_argument("--out", default=os.path.join("eval", "runs", "answers.csv"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", default="", help="только эти id через запятую (проба)")
    ap.add_argument("--resume", action="store_true", help="не переспрашивать то, что уже есть в --out")
    a = ap.parse_args()
    if llm.PROVIDER == "mock":
        raise SystemExit("Нужен ключ ИИ в .env (OPENAI_API_KEY или ANTHROPIC_API_KEY): без него ответы не пишутся.")
    rows = list(csv.DictReader(open(a.testset, encoding="utf-8")))
    if a.ids:
        keep = set(a.ids.split(","))
        rows = [r for r in rows if r["id"] in keep]
    if a.limit:
        rows = rows[: a.limit]
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    stat = dict(n=0, answered=0, cite=0, doc_ok=0, art_ok=0, gold_n=0, meta_ok=0, meta_n=0, refuse_ok=0, trap_n=0,
                false_no=0, ans_n=0, leak=0, tin=0, tout=0)
    total, done, fails = len(rows), [], 0
    if a.resume:
        lock = open(a.out + ".lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("Этот прогон уже идёт в другом окне: второй не запускаю, чтобы не платить дважды.")
        want = {r["id"]: r["question"] for r in rows}
        done = [r for r in read_done(a.out) if want.get(r["id"]) == r["question"]]
        have = {r["id"] for r in done}
        rows = [r for r in rows if r["id"] not in have]
        print(f"готово раньше {len(done)}, осталось {len(rows)}, модель {llm.OPENAI_MODEL}", flush=True)
    tmp = a.out + ".tmp" if a.resume else a.out     # готовое переписываем через временный файл, чтобы не потерять
    f = open(tmp, "w", encoding="utf-8", newline="")
    out = csv.writer(f)
    out.writerow(COLS)
    out.writerows([[r[c] for c in COLS] for r in done])
    f.flush()
    if a.resume:
        os.replace(tmp, a.out)
    t0 = time.time()
    for r in rows:
        res = rag_api.answer_item({"id": r["id"], "question": r["question"]}, {"top_k": 5, "temperature": 0, "seed": 42})
        ans, no = res.get("answer") or "", bool(res.get("no_answer"))
        u = res.get("usage") or {}
        stat["tin"] += u.get("input_tokens", 0); stat["tout"] += u.get("output_tokens", 0)
        if res.get("status") in ("error", "timeout"):
            print(r["id"], "ОШИБКА", res.get("error"), flush=True)
            if a.resume:
                fails += 1
                if fails >= MAX_FAILS:
                    print(f"{MAX_FAILS} сбоев подряд, останавливаюсь", flush=True); break
                continue
        fails = 0
        cited = [(c["doc_id"], c["article"]) for c in res.get("citations") or []]
        gold = [(g.split("#")[0], g.split("#")[1]) for g in (r.get("gold") or "").split(";") if g]
        gd = {d for d, _ in gold}
        stat["n"] += 1
        doc_ok = art_ok = meta_ok = ""
        if not no:
            stat["answered"] += 1
            stat["cite"] += bool(re.search(r"\[\d+\]", ans))
        if gold and r["expect"] == "answer":
            stat["gold_n"] += 1; stat["ans_n"] += 1
            doc_ok = any(d in gd for d, _ in cited); art_ok = any((d, x) in gold for d, x in cited)
            stat["doc_ok"] += doc_ok; stat["art_ok"] += art_ok; stat["false_no"] += no
        if r.get("overview") == "1":
            stat["meta_n"] += 1
            meta_ok = (not no) and bool(re.search(r"\b(O[‘'ʻ`]?RQ-\d+|\d+-[IVX]+)", ans)) and bool(re.search(r"\b(19|20)\d\d\b", ans))
            stat["meta_ok"] += meta_ok
        if r["expect"] == "no_answer":
            stat["trap_n"] += 1; stat["refuse_ok"] += no
        stat["leak"] += bool(re.search(r"kontekst|context", ans, re.I))
        ctx = [{"rank": c["rank"], "doc": c["doc_id"], "article": c.get("article"), "title": c.get("doc_title"),
                "used": c.get("used_in_answer", False), "text": (c.get("text") or "")[: rag_api.FULL_CTX_CHARS]} for c in res.get("contexts") or []]
        out.writerow([r["id"], r["question"], int(no), ans, " ".join(f"{d}#{x}" for d, x in cited), doc_ok, art_ok, meta_ok,
                      r.get("expect", ""), json.dumps(ctx, ensure_ascii=False)])
        f.flush()
        print(r["id"], "NO" if no else "ok", ans[:90].replace("\n", " "), flush=True)
    if a.resume:
        return resume_summary(a.out, total, stat, time.time() - t0)
    p = lambda x, n: f"{100 * x / n:.1f}%" if n else "-"
    print(f"\nвопросов {stat['n']} за {time.time() - t0:.0f} с")
    print("ссылки [n] в ответах      ", p(stat["cite"], stat["answered"]))
    print("ссылка на верный документ ", p(stat["doc_ok"], stat["gold_n"]))
    print("ссылка на верную статью   ", p(stat["art_ok"], stat["gold_n"]))
    print("лишние отказы             ", p(stat["false_no"], stat["ans_n"]))
    print("номер+год у обзоров закона", p(stat["meta_ok"], stat["meta_n"]))
    print("отказ на ловушках         ", p(stat["refuse_ok"], stat["trap_n"]))
    print("утечки «kontekst»         ", stat["leak"])
    print(f"токены: вход {stat['tin']:,}, выход {stat['tout']:,} (модель {llm.OPENAI_MODEL})".replace(",", " "))


def resume_summary(path, total, stat, sec):
    """Цифры по всему файлу, а не только по этому запуску."""
    from track import answer_metrics
    rows = read_done(path)
    m = answer_metrics(rows)
    print(f"\nответов {len(rows)} из {total}, этот запуск {sec:.0f} с")
    for name, k in (("ссылки [n] в ответах", "cite_pct"), ("верный документ", "doc_ok_pct"),
                    ("верная статья", "art_ok_pct"), ("лишние отказы", "false_refusal_pct"),
                    ("номер+год у обзоров закона", "meta_ok_pct"), ("отказ на ловушках", "trap_refusal_pct")):
        print(f"{name:27}", "-" if m[k] is None else f"{m[k]:.1f}%")
    print(f"токены этого запуска: вход {stat['tin']:,}, выход {stat['tout']:,}".replace(",", " "))
    if len(rows) < total:
        print(f"НЕ ГОТОВО: осталось {total - len(rows)}. Та же команда продолжит с этого места.")
        sys.exit(3)


if __name__ == "__main__":
    main()
