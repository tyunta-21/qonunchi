#!/usr/bin/env python3
"""Ответы бота на своих 287 вопросах: проверка, что настройки не подогнаны под LEX_100 (нужен ключ ИИ в .env).

  python eval/own_eval.py --out eval/runs/own287_0.3.18_gpt-5.4-mini.csv
  python eval/own_eval.py --out ... --summary      # только цифры по готовому файлу, без ИИ
  python eval/own_eval.py --out ... --ids compound,q023   # только составные вопросы и q023

Берёт пять наборов: dev_set, final_set, holdout2_20, holdout_50, testset_100. Метрики RAG и судью не запускает.
Каждый ответ сразу пишется в --out. Повторный запуск с тем же --out продолжает с места остановки: готовые вопросы
не переспрашиваются, а сбойные (в файл они не попадают) задаются снова.
--max-tokens — предел токенов бота за сутки UTC (сброс бесплатного лимита OpenAI). Считается вместе с тем, что уже
потрачено сегодня и записано в этом файле; попытки, закончившиеся сбоем, в счёт не попадают.
Код выхода: 0 — готовы все вопросы, 3 — остановлено раньше (предел или сбои подряд).

Колонки те же, что у answer_eval.py (файл подходит для judge_eval.py --rag), и ещё set, category, tokens, day.
"""
import argparse, csv, datetime as dt, fcntl, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, HERE)
from track import answer_metrics  # noqa: E402

SETS = ("dev_set", "final_set", "holdout2_20", "holdout_50", "testset_100")
COLS = ["id", "question", "no_answer", "answer", "cited", "doc_ok", "art_ok", "meta_ok", "expect", "contexts",
        "set", "category", "tokens", "day"]
MAX_FAILS = 5      # сбоев подряд: кончились деньги, лимит или интернет


def today():
    return dt.datetime.now(dt.timezone.utc).date().isoformat()


def questions():
    for s in SETS:
        for r in csv.DictReader(open(os.path.join(HERE, s + ".csv"), encoding="utf-8-sig")):
            yield dict(r, set=s)


def read(path):
    """Готовые строки; оборванная на полуслове последняя строка отбрасывается (вопрос зададим снова)."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return [r for r in csv.DictReader(f) if r.get("day") and len(r["day"]) == 10]


def write(path, rows):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLS); w.writeheader(); w.writerows(rows)
    os.replace(tmp, path)


def summary(rows, total):
    line = lambda name, m: print(f"{name:12} {m['questions']:4} {m['doc_ok_pct'] or 0:9.1f} {m['art_ok_pct'] or 0:8.1f} "
                                 f"{m['false_refusal_pct'] or 0:8.1f}")
    print(f"\nответов {len(rows)} из {total}")
    print(f"{'набор':12} {'n':>4} {'документ%':>9} {'статья%':>8} {'отказы%':>8}")
    for s in SETS:
        part = [r for r in rows if r["set"] == s]
        if part:
            line(s, answer_metrics(part))
    if rows:
        m = answer_metrics(rows)
        line("всего", m)
        print(f"отказ на ловушках: {m['trap_refusal_pct']}%, ссылки [n] в ответах: {m['cite_pct']}%")
    print("токены бота:", f"{sum(int(r['tokens']) for r in rows):,}".replace(",", " "))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-tokens", type=int, default=2_300_000)
    ap.add_argument("--limit", type=int, default=0, help="не больше N новых вопросов (проба)")
    ap.add_argument("--ids", default="", help="только эти вопросы, через запятую; compound = похожие на составные")
    ap.add_argument("--summary", action="store_true", help="только напечатать цифры по --out")
    a = ap.parse_args()
    qs = list(questions())
    if a.ids:
        from app.rag_api import _maybe_compound
        ids = {x.strip() for x in a.ids.split(",")}
        qs = [q for q in qs if q["id"] in ids or ("compound" in ids and _maybe_compound(q["question"]))]
    if a.summary:
        want = {q["id"] for q in qs}
        return summary([r for r in read(a.out) if r["id"] in want], len(qs))

    lock = open(a.out + ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit("Этот прогон уже идёт в другом окне: второй не запускаю, чтобы не платить дважды.")

    from app import llm, rag_api
    if llm.PROVIDER == "mock":
        raise SystemExit("Нужен ключ ИИ в .env (OPENAI_API_KEY или ANTHROPIC_API_KEY): без него ответы не пишутся.")
    rows = read(a.out)
    write(a.out, rows)
    done = {r["id"] for r in rows}
    todo = [q for q in qs if q["id"] not in done]
    if a.limit:
        todo = todo[: a.limit]
    spent = sum(int(r["tokens"]) for r in rows if r["day"] == today())
    print(f"готово раньше {len(done)}, осталось {len(todo)}, модель {llm.OPENAI_MODEL}", flush=True)
    fails, t0, stop, last_day = 0, time.time(), "", today()
    with open(a.out, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLS)
        for i, q in enumerate(todo, 1):
            if today() != last_day:      # после 00:00 UTC лимит OpenAI новый
                spent, last_day = 0, today()
            if spent >= a.max_tokens:
                stop = f"дошли до предела {a.max_tokens} токенов за сутки"; break
            res = rag_api.answer_item({"id": q["id"], "question": q["question"]},
                                      {"top_k": 5, "temperature": 0, "seed": 42})
            if res["status"] in ("error", "timeout"):
                fails += 1
                print(q["id"], "ОШИБКА", (res["error"] or {}).get("message"), flush=True)
                if fails >= MAX_FAILS:
                    stop = f"{MAX_FAILS} сбоев подряд"; break
                continue
            fails = 0
            ans, no = res["answer"] or "", res["no_answer"]
            cited = [(c["doc_id"], c["article"]) for c in res["citations"]]
            expect = "answer" if q["answerable"].strip().lower() == "true" else "no_answer"
            gold = (q["expected_doc_id"], q["expected_article"])
            doc_ok = art_ok = ""
            if expect == "answer":
                doc_ok, art_ok = any(d == gold[0] for d, _ in cited), gold in cited
            tokens = res["usage"]["input_tokens"] + res["usage"]["output_tokens"]
            spent += tokens
            ctx = [{"rank": c["rank"], "doc": c["doc_id"], "article": c["article"], "title": c["doc_title"],
                    "used": c["used_in_answer"], "text": (c.get("text") or "")[: rag_api.FULL_CTX_CHARS]}
                   for c in res["contexts"]]
            row = dict(zip(COLS, [q["id"], q["question"], int(no), ans, " ".join(f"{d}#{x}" for d, x in cited), doc_ok,
                                  art_ok, "", expect, json.dumps(ctx, ensure_ascii=False), q["set"], q["category"],
                                  tokens, last_day]))
            w.writerow(row); f.flush()
            rows.append({k: str(v) for k, v in row.items()})
            print(f"{i}/{len(todo)} {q['id']} {'NO' if no else 'ok'} токенов сегодня {spent}", flush=True)
    summary(rows, len(qs))
    left = len(qs) - len(rows)
    print(f"время {time.time() - t0:.0f} с")
    if left:
        print(f"НЕ ГОТОВО: осталось {left}" + (f" ({stop})" if stop else "") + ". Та же команда продолжит с этого места.")
        sys.exit(3)
    print("ГОТОВО: есть ответы на все вопросы")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("\nОстановлено. Готовые ответы сохранены, та же команда продолжит с этого места.")
