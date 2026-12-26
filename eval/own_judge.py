#!/usr/bin/env python3
"""Судья «верно / частично / неверно / нет ответа» для своих 287 вопросов (ответы пишет own_eval.py).

  python eval/own_judge.py eval/runs/own287_0.3.18_gpt-5.4-mini.csv
  python eval/own_judge.py ... --dry-run      # без ИИ: сколько текста уйдёт судье

Вызов судьи, оценки и балл те же, что в judge_eval.py, но образцов от других ботов для этих вопросов нет, поэтому
подсказка судье своя, а эталон такой:
  - текст нужной статьи из data/laws.db и короткий ответ из набора, если он записан (160 вопросов из 287);
  - если бот сослался на другую статью, судья видит и её: норма может повторяться в двух законах;
  - для вопросов-ловушек верен только отказ.
Поэтому балл сравнивается с LEX_100 лишь приблизительно.
Отказ на вопрос, у которого есть ответ, судье не отправляется: это всегда «нет ответа» (судья путал его с ловушкой).

Оценки лежат в <ответы>_judged_<модель>.csv. Повторный запуск берёт их оттуда (кроме сбоев и изменившихся ответов).
"""
import argparse, collections, csv, json, os, sqlite3, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import judge_eval as je  # noqa: E402
from own_eval import SETS, questions, read  # noqa: E402

LAWS = os.path.join(os.path.dirname(HERE), "data", "laws.db")
GOLD_CHARS, CITED_CHARS, CITED_N = 5000, 1500, 3
TRAP = "The law base has no answer to this question: a clear refusal is the only correct answer."
FALSE_REFUSAL = ("нет ответа", "лишний отказ: ответ в базе есть")

PROMPT = """You grade answers of a legal question-answering bot about the legislation of Uzbekistan.
You get the question, a reference and the answer. The reference holds the text of the law article that answers the
question and sometimes a short expected answer. It may also hold other articles the bot cited. Grades:
- "верно": answers every part of the question correctly; the key facts (numbers, terms, conditions) agree with the
  reference; small extra details are fine.
- "частично": correct as far as it goes, but misses a part of the question or a key fact/condition that the
  question asks about, or is too vague to be fully useful.
- "неверно": states a wrong key fact, wrong number or wrong law, or answers a different question.
- "нет ответа": a refusal ("not found", "cannot answer") or no substantive answer.
The article usually says more than was asked: do NOT lower the grade for article content the question does not ask
about. The answer may rest on another article: if a cited article states a rule that really answers the question,
that is as good as the reference article. The short expected answer may be incomplete; if it disagrees with the
article text, trust the article.
If the reference says that the law base has no answer, then a clear refusal is "верно" and an invented answer is
"неверно". Do not reward length: a short answer that has every key fact is "верно".
Reply with JSON only: {"grade": "<one of the four>", "missing": "<what is missing or wrong, in a few words>"}"""


def article(con, doc_id, art):
    """Заголовок и текст статьи; узбекская редакция, если её нет — любая."""
    r = con.execute("SELECT d.title, a.heading, a.text FROM articles a JOIN docs d ON d.key = a.key AND d.lang = a.lang "
                    "WHERE a.key = ? AND a.article = ? ORDER BY a.lang = 'uz' DESC", (doc_id.split(":")[1], art)).fetchone()
    return f"{r[0]}\n{r[1]}\n{r[2][:GOLD_CHARS]}" if r else ""


def reference(con, q, r):
    if r["expect"] == "no_answer":
        return TRAP
    parts = []
    if q["expected_answer"].strip():
        parts.append("Short expected answer: " + q["expected_answer"].strip())
    text = article(con, q["expected_doc_id"], q["expected_article"])
    if text:
        parts.append("Law article that answers the question:\n" + text)
    if not parts:
        raise SystemExit(f"{q['id']}: в базе нет статьи {q['expected_doc_id']} {q['expected_article']}")
    if r["art_ok"] != "True":
        cited = [c for c in json.loads(r["contexts"] or "[]") if c.get("used")][:CITED_N]
        parts += [f"Other article cited by the bot:\n{c['title']}, {c['article']}\n{c['text'][:CITED_CHARS]}" for c in cited]
    return "\n\n".join(parts)


def false_refusal(r):
    return r["no_answer"] == "1" and r["expect"] != "no_answer"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("answers", help="CSV из eval/own_eval.py")
    ap.add_argument("--out", default="")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--dry-run", action="store_true", help="только посчитать объём текста, без ИИ")
    a = ap.parse_args()
    je.MODEL = os.environ.get("JUDGE_MODEL", "gpt-4.1-mini")
    je.PROMPT = PROMPT
    csv.field_size_limit(sys.maxsize)
    qs = {q["id"]: q for q in questions()}
    ours = read(a.answers)
    if not ours:
        raise SystemExit(f"Нет ответов в {a.answers}")
    con = sqlite3.connect(LAWS)
    items = {}
    for i, r in enumerate(ours):
        if false_refusal(r):
            continue
        ans = "(refusal) " + r["answer"] if r["no_answer"] == "1" else r["answer"]
        items[i] = (r["question"], reference(con, qs[r["id"]], r), [], ans)
    if a.dry_run:
        n = sum(len(PROMPT) + len(q) + len(ref) + min(len(x), 3000) for q, ref, _, x in items.values())
        print(f"вопросов {len(ours)}, судье {len(items)}, символов для судьи {n}")
        return
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("Нужен OPENAI_API_KEY в .env")

    out = a.out or a.answers.replace(".csv", f"_judged_{je.MODEL}.csv")
    known = {}
    if os.path.exists(out):
        for x in csv.DictReader(open(out, encoding="utf-8")):
            if x["grade"] in je.GRADES:
                known[(x["id"], x["answer"])] = (x["grade"], x["missing"])
    t0 = time.time()
    todo = [i for i in items if (ours[i]["id"], ours[i]["answer"]) not in known]
    got = dict(zip(todo, je.run([items[i] for i in todo], a.workers)))
    res = [FALSE_REFUSAL if i not in items else got[i] if i in got else known[(r["id"], r["answer"])]
           for i, r in enumerate(ours)]
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "question", "grade", "missing", "set", "category", "art_ok", "answer"])
        for r, (g, miss) in zip(ours, res):
            w.writerow([r["id"], r["question"], g, miss, r["set"], r["category"], r["art_ok"], r["answer"]])

    print(f"вопросов {len(ours)}, оценено сейчас {len(todo)}, за {time.time() - t0:.0f} с, модель судьи {je.MODEL}")
    print(f"{'набор':12} {'n':>4} " + " ".join(f"{g:>10}" for g in je.GRADES) + f" {'балл из 100':>12}")
    for s in SETS + ("всего",):
        gs = [g for r, (g, _) in zip(ours, res) if s in (r["set"], "всего") and g != "error"]
        if gs:
            c = collections.Counter(gs)
            print(f"{s:12} {len(gs):4} " + " ".join(f"{c[g]:10}" for g in je.GRADES)
                  + f" {100 * je.score(gs) / len(gs):12.1f}")
    err = sum(g == "error" for g, _ in res)
    print("токены судьи:", f"{sum(je.TOKENS):,}".replace(",", " "))
    if err:
        print(f"сбоев {err}: та же команда спросит только их")
        sys.exit(3)


if __name__ == "__main__":
    main()
