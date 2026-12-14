#!/usr/bin/env python3
"""Записывает прогон оценки в MLflow (локально, без сервера и без токенов ИИ).

  pip install -r requirements-eval.txt
  python eval/track.py --answers eval/runs/answers_0.3.15_gpt-5.4-mini_rag.csv \\
      [--judged ..._judged_gpt-4.1-mini.csv] [--rag ..._rag_rag.csv] \\
      [--retrieval eval/lex100_retrieval.csv] [--mode full] [--note "что меняли"]
  mlflow ui --backend-store-uri sqlite:///mlflow.db      # открыть http://127.0.0.1:5000

Скрипт ничего не спрашивает у ИИ: он читает CSV, которые уже написали answer_eval.py и judge_eval.py, и считает
по ним те же цифры, что печатают эти скрипты. --retrieval запускает офлайн-проверку поиска (retrieval_eval.py,
нужна data/laws.db, ключ не нужен).

Что попадает в MLflow:
  параметры — версия конвейера (PIPELINE_VERSION), модель ответа, модель переписывания запроса, судья,
              числовые настройки поиска из app/rag_api.py (SEM_WEIGHT, PAS_K, GEN_CONTEXTS…), тестовый набор;
  метрики   — балл судьи, верно/частично/неверно/нет ответа, верная статья и документ, лишние отказы, отказ на
              ловушках, faithfulness, answer relevancy, context precision, Hit@5, MRR…;
  теги      — коммит и ветка git, режим (test/probe/full), заметка;
  артефакты — сами CSV (ответы, оценки судьи, RAG-метрики) и rag_config.json.

Куда пишется: sqlite:///<папка>/mlflow.db и <папка>/mlartifacts, где <папка> — QONUNCHI_MLFLOW_DIR или корень
репозитория. Если задана MLFLOW_TRACKING_URI, пишется туда (например, на свой сервер MLflow).
Без установленного mlflow скрипт просто печатает метрики.
"""
import argparse, ast, collections, csv, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPERIMENT = os.environ.get("MLFLOW_EXPERIMENT_NAME", "qonunchi-lex100")
csv.field_size_limit(sys.maxsize)


def rows_of(path):
    return list(csv.DictReader(open(path, encoding="utf-8"))) if path else []


def pct(x, n):
    return round(100 * x / n, 2) if n else None


def rag_config():
    """PIPELINE_VERSION и числовые настройки верхнего уровня из app/rag_api.py (без импорта: база не нужна)."""
    tree = ast.parse(open(os.path.join(ROOT, "app", "rag_api.py"), encoding="utf-8").read())
    cfg = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name.isupper() and isinstance(node.value, ast.Constant) and isinstance(node.value.value, (int, float, str)) \
                    and not isinstance(node.value.value, bool) and len(str(node.value.value)) <= 40:
                cfg[name] = node.value.value
    return cfg


def answer_metrics(rows):
    """Те же цифры, что печатает answer_eval.py, по его CSV."""
    yes = lambda v: v in ("True", "1")
    ans = [r for r in rows if r["no_answer"] != "1"]
    gold = [r for r in rows if r.get("expect") == "answer" and r.get("doc_ok") in ("True", "False")]
    meta = [r for r in rows if r.get("meta_ok") in ("True", "False")]
    traps = [r for r in rows if r.get("expect") == "no_answer"]
    return {
        "questions": len(rows),
        "answered": len(ans),
        "cite_pct": pct(sum(bool(re.search(r"\[\d+\]", r["answer"])) for r in ans), len(ans)),
        "doc_ok_pct": pct(sum(yes(r["doc_ok"]) for r in gold), len(gold)),
        "art_ok_pct": pct(sum(yes(r["art_ok"]) for r in gold), len(gold)),
        "false_refusal_pct": pct(sum(r["no_answer"] == "1" for r in gold), len(gold)),
        "meta_ok_pct": pct(sum(yes(r["meta_ok"]) for r in meta), len(meta)),
        "trap_refusal_pct": pct(sum(r["no_answer"] == "1" for r in traps), len(traps)),
    }


def judge_metrics(rows):
    """Оценки judge_eval.py: верно / частично / неверно / нет ответа и балл (верно = 1, частично = 0.5)."""
    c = collections.Counter(r["grade"] for r in rows)
    ok = sum(v for g, v in c.items() if g != "error")
    score = c["верно"] + 0.5 * c["частично"]
    return {"judge_correct": c["верно"], "judge_partial": c["частично"], "judge_wrong": c["неверно"],
            "judge_no_answer": c["нет ответа"], "judge_errors": c["error"], "judge_score": score,
            "judge_score_pct": pct(score, ok)}


def rag_metrics(rows):
    """Средние faithfulness / answer relevancy / context precision из judge_eval.py --rag."""
    out = {}
    for col, name in (("faithfulness", "faithfulness"), ("relevancy", "answer_relevancy"),
                      ("context_precision", "context_precision")):
        xs = [float(r[col]) for r in rows if r.get(col)]
        if xs:
            out[name] = round(sum(xs) / len(xs), 4)
            out[name + "_n"] = len(xs)
    return out


def git(*args):
    try:
        return subprocess.check_output(["git", "-C", ROOT, *args], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


def setup_mlflow(mlflow):
    if not os.environ.get("MLFLOW_TRACKING_URI"):
        d = os.path.abspath(os.path.expanduser(os.environ.get("QONUNCHI_MLFLOW_DIR", ROOT)))
        os.makedirs(d, exist_ok=True)
        mlflow.set_tracking_uri("sqlite:///" + os.path.join(d, "mlflow.db"))
        if mlflow.get_experiment_by_name(EXPERIMENT) is None:
            mlflow.create_experiment(EXPERIMENT, artifact_location="file://" + os.path.join(d, "mlartifacts"))
    mlflow.set_experiment(EXPERIMENT)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--answers", help="CSV из eval/answer_eval.py")
    ap.add_argument("--judged", help="CSV из eval/judge_eval.py (верно/частично)")
    ap.add_argument("--rag", help="CSV из eval/judge_eval.py --rag")
    ap.add_argument("--retrieval", help="тестовый CSV для офлайн-проверки поиска (eval/lex100_retrieval.csv)")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--mode", default="", help="test / probe / full")
    ap.add_argument("--testset", default="eval/lex100_answers.csv")
    ap.add_argument("--run-name", default="")
    ap.add_argument("--note", default="", help="короткая заметка: что меняли в этой версии")
    ap.add_argument("--dry-run", action="store_true", help="только напечатать, в MLflow не писать")
    a = ap.parse_args()
    if not (a.answers or a.judged or a.rag or a.retrieval):
        ap.error("нужен хотя бы один из --answers, --judged, --rag, --retrieval")

    cfg = rag_config()
    params = {"pipeline_version": cfg.get("PIPELINE_VERSION", ""),
              "answer_model": os.environ.get("OPENAI_MODEL", ""),
              "kw_model": os.environ.get("OPENAI_KW_MODEL", ""),
              "judge_model": os.environ.get("JUDGE_MODEL", ""),
              "ai_provider": os.environ.get("AI_PROVIDER", ""),
              "semantic": os.environ.get("SEMANTIC", "1"),
              "testset": a.testset, "k": a.k}
    params.update({"cfg." + k: v for k, v in cfg.items() if k != "PIPELINE_VERSION"})

    metrics = {}
    if a.answers:
        metrics.update(answer_metrics(rows_of(a.answers)))
    if a.judged:
        metrics.update(judge_metrics(rows_of(a.judged)))
    if a.rag:
        metrics.update(rag_metrics(rows_of(a.rag)))
    if a.retrieval:
        sys.path.insert(0, os.path.join(ROOT, "eval"))
        os.environ["AI_PROVIDER"] = "mock"
        import retrieval_eval
        r = retrieval_eval.evaluate(rows_of(a.retrieval), a.k)
        metrics.update({"retrieval_" + k: round(v, 4) for k, v in r.items()})
        params["retrieval_testset"] = a.retrieval
    metrics = {k: v for k, v in metrics.items() if v is not None}

    tags = {"git_commit": git("rev-parse", "--short", "HEAD"), "git_branch": git("rev-parse", "--abbrev-ref", "HEAD"),
            "git_dirty": str(bool(git("status", "--porcelain", "--untracked-files=no"))), "mode": a.mode}
    if a.note:
        tags["mlflow.note.content"] = a.note
    name = a.run_name or " ".join(x for x in (params["pipeline_version"], params["answer_model"], a.mode) if x)

    for k, v in metrics.items():
        print(f"{k:24} {v}")
    if a.dry_run:
        return
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    try:
        import mlflow
    except ImportError:
        print("mlflow не установлен (pip install -r requirements-eval.txt): метрики выше в MLflow не записаны")
        return
    setup_mlflow(mlflow)
    with mlflow.start_run(run_name=name or None) as run:
        mlflow.log_params(params)
        mlflow.set_tags(tags)
        if metrics:
            mlflow.log_metrics(metrics)
        mlflow.log_dict(cfg, "rag_config.json")
        for p in (a.answers, a.judged, a.rag):
            if p and os.path.exists(p):
                mlflow.log_artifact(p, "csv")
        print(f"\nMLflow: эксперимент {EXPERIMENT}, прогон «{name}» ({run.info.run_id[:8]}), {mlflow.get_tracking_uri()}")


if __name__ == "__main__":
    main()
