#!/usr/bin/env python3
"""Разбор ошибок LEX_100: ошибка ПОИСКА или ошибка ГЕНЕРАЦИИ (без ИИ, 0 токенов).

  python eval/error_split.py eval/runs/answers_0.3.13_gpt-5.4-mini_judged_gpt-4.1-mini.csv \
      [--answers eval/runs/answers_0.3.13_gpt-5.4-mini.csv] [--k 5] [--out eval/runs/error_split.csv]

Для каждого вопроса, где судья поставил не «верно»:
  поиск     — нужной статьи (для обзора закона: любой статьи нужного документа) нет в топ-k поиска
              и ответ на неё не сослался;
  генерация — нужная статья нашлась (или ответ сам на неё сослался), а ответ всё равно не «верно».
Вопросы-ловушки (expect=no_answer) считаются отдельно: там эталона в базе нет.
Поиск здесь офлайн, как в retrieval_eval.py (без переписывания запроса ИИ), поэтому если ответ сослался на эталон,
вопрос засчитывается как «нашлось», даже когда офлайн-поиск его не достал.
"""
import argparse, collections, csv, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["AI_PROVIDER"] = "mock"
from app import rag_api  # noqa: E402

EV = os.path.dirname(os.path.abspath(__file__))


def qtype(q, overview, expect):
    """Грубый тип вопроса по словам узбекского вопроса."""
    s = q.lower()
    if expect == "no_answer":
        return "ловушка"
    if overview == "1":
        return "обзор закона"
    if re.search(r"\bqachon|muddat|\bkun\b|kunda|kun ichida|\boy\b|yil(da|i)?\b", s):
        return "срок/дата"
    if re.search(r"\bnecha|\bqancha|miqdor|foiz|summa|\bbhm\b|eng kam", s):
        return "число/размер"
    if re.search(r"\bkim\b|kimlar|qaysi (organ|idora|vazirlik|davlat organi)|kimga|kim tomonidan", s):
        return "кто/какой орган"
    if re.search(r"(mumkin|shart|kerak|bor|majbur|huquqli|lozim)mi\b|\w+(adi|ydi|gan)mi\b|\bmi\?", s):
        return "да/нет"
    return "прочее"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("judged", help="*_judged*.csv из judge_eval.py (id, grade, missing, answer)")
    ap.add_argument("--answers", help="answers_*.csv из answer_eval.py (колонка cited); по умолчанию рядом с judged")
    ap.add_argument("--k", type=int, default=5); ap.add_argument("--out")
    a = ap.parse_args()
    if not a.answers:
        guess = re.sub(r"_judged.*\.csv$", ".csv", a.judged)
        a.answers = guess if os.path.exists(guess) and guess != a.judged else None
    tests = {r["id"]: r for r in csv.DictReader(open(os.path.join(EV, "lex100_answers.csv"), encoding="utf-8"))}
    judged = {r["id"]: r for r in csv.DictReader(open(a.judged, encoding="utf-8"))}
    cited = {}
    if a.answers:
        for r in csv.DictReader(open(a.answers, encoding="utf-8")):
            cited[r["id"]] = [tuple(c.split("#", 1)) for c in (r.get("cited") or "").split() if "#" in c]
    rows, kinds = [], collections.Counter()
    by_type = collections.defaultdict(collections.Counter)
    for tid, t in tests.items():
        j = judged.get(tid)
        if not j:
            continue
        grade, exp, ov = j["grade"], t.get("expect", "answer"), t.get("overview") == "1"
        gold = [(g.split("#")[0], g.split("#")[1]) for g in (t.get("gold") or "").split(";") if "#" in g]
        gs, gd = set(gold), {d for d, _ in gold}
        rel = lambda x: (x in gs) or (ov and x[0] in gd)
        rank = ""
        if gold:
            ctx, _ = rag_api.retrieve(rag_api.expand(t["question"]), "uz", None, max(a.k, rag_api.GEN_CONTEXTS))
            top = [(f"lex:{c[2]['key']}", c[2]["article"]) for c in ctx]
            rank = next((i + 1 for i, x in enumerate(top) if rel(x)), "")
        cg = any(rel(x) for x in cited.get(tid, []))
        typ = qtype(t["question"], t.get("overview"), exp)
        by_type[typ]["n"] += 1
        if grade == "верно":
            by_type[typ]["верно"] += 1
            continue
        if exp == "no_answer":
            kind = "ловушка"
        elif (rank and rank <= a.k) or cg:
            kind = "генерация"
        else:
            kind = "поиск"
        kinds[kind] += 1; by_type[typ][kind] += 1
        rows.append(dict(id=tid, type=typ, grade=grade, kind=kind, gold_rank=rank, cited_gold=int(cg),
                         question=t["question"], gold=t.get("gold", ""), missing=j.get("missing", ""),
                         answer=(j.get("answer") or "")[:400].replace("\n", " ")))
    out = a.out or os.path.join(os.path.dirname(a.judged), "error_split.csv")
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["id"])
        w.writeheader(); w.writerows(rows)
    bad = len(rows)
    p = lambda x: f"{100 * x / bad:.0f}%" if bad else "-"
    print(f"оценено {len(judged)}, не «верно» {bad}" + ("" if a.answers else "  (без --answers: ссылки ответа не учтены)"))
    for k in ("поиск", "генерация", "ловушка"):
        print(f"  {k:10s} {kinds[k]:3d}  {p(kinds[k])}")
    print(f"\n{'тип вопроса':16s} всего верно поиск генер. ловушка")
    for typ, c in sorted(by_type.items(), key=lambda x: -x[1]["n"]):
        print(f"{typ:16s} {c['n']:5d} {c['верно']:5d} {c['поиск']:5d} {c['генерация']:6d} {c['ловушка']:7d}")
    print("\nне «верно» (id тип оценка вид ранг_эталона):")
    for r in rows:
        print(f"  {r['id']:>3} {r['type']:15s} {r['grade']:10s} {r['kind']:9s} {r['gold_rank'] or '-':>2}  {r['question'][:60]}")
    print(f"\nтаблица: {out}")


if __name__ == "__main__":
    main()
