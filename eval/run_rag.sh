#!/bin/bash
# Метрики faithfulness / answer relevancy / context precision на LEX_100 (Mac, ключ в ~/Projects/qonunchi/.env).
#   bash eval/run_rag.sh test   — 5 вопросов: бот + метрики (~50k mini-токенов)
#   bash eval/run_rag.sh probe  — вопросы из IDS (по умолчанию 15): бот + метрики + судья (~0.15M mini-токенов)
#   bash eval/run_rag.sh full   — 100 вопросов: бот (~0.55M), метрики (~0.5M), обычный судья с --reuse
# Ветка: BRANCH=main bash eval/run_rag.sh full (по умолчанию long-docs). Логи в $QDIR/logs/.
# Папка с data/.env/.venv: QDIR (по умолчанию ~/Projects/qonunchi, если её нет — ~/Downloads/qonunchi).
# Итог прогона пишется в MLflow ($QDIR/mlflow.db), если стоит mlflow: .venv/bin/pip install -r requirements-eval.txt
# Посмотреть: cd ~/Projects/qonunchi && .venv/bin/mlflow ui --backend-store-uri sqlite:///mlflow.db. Заметка: NOTE="что меняли".
set -e
Q=${QDIR:-$HOME/Projects/qonunchi}; [ -d "$Q/data" ] || [ -n "$QDIR" ] || Q=$HOME/Downloads/qonunchi
[ -d "$Q/data" ] && [ -e "$Q/.env" ] || { echo "нет $Q/data или $Q/.env: задайте QDIR=папка_с_данными"; exit 1; }
MODE=${1:-test}; R=$Q/eval/runs; B=/tmp/qbranch; M=${OPENAI_MODEL:-gpt-5.4-mini}
BR=${BRANCH:-long-docs}
IDS=${IDS:-49,54,35,23,46,59,78,90,91,92,97,100,55,60,11}
mkdir -p $R $Q/logs
if [ ! -d $B/.git ]; then
  git clone -q https://github.com/tyunta-21/qonunchi.git $B
fi
# ссылки на данные: старый /tmp/qbranch мог смотреть в другую папку (~/Downloads) — перенаправляем на $Q
[ "$(readlink $B/data)" = "$Q/data" ] || { rm -rf $B/data $B/.env $B/.venv; ln -s $Q/data $B/data; ln -s $Q/.env $B/.env; ln -s $Q/.venv $B/.venv; }
cd $B; git fetch -q origin $BR && git checkout -q FETCH_HEAD
cp $Q/eval/lex100_graded.csv eval/ 2>/dev/null || true
PF=$(.venv/bin/python -c "import sqlite3;print(sqlite3.connect('data/passages.db').execute(\"select v from meta where k='format'\").fetchone()[0])" 2>/dev/null || echo 0)
[ "$PF" = "$(grep -m1 '^FORMAT' build_passages.py | cut -d'"' -f2)" ] || { echo "строю индекс отрывков data/passages.db (1–3 мин)…"; .venv/bin/python build_passages.py data/laws.db | tail -1; }
V=$(grep -m1 PIPELINE_VERSION app/rag_api.py | cut -d'"' -f2); PY=.venv/bin/python
LIMIT=""; SUF="_rag"
[ "$MODE" = "test" ] && { LIMIT="--limit 5"; SUF="_rag_test"; }
[ "$MODE" = "probe" ] && { LIMIT="--ids $IDS"; SUF="_rag_probe"; }
A=$R/answers_${V}_$M$SUF.csv; LOG=$Q/logs/rag_${MODE}_$(date +%H%M).log
echo "ветка $BR, версия $V, модель $M, лог $LOG"
OPENAI_MODEL=$M OPENAI_KW_MODEL=gpt-4.1-mini $PY eval/answer_eval.py eval/lex100_answers.csv $LIMIT --out $A > $LOG 2>&1
tail -9 $LOG
echo; echo "== метрики RAG (судья ${JUDGE_MODEL:-gpt-4.1-mini})"
$PY eval/judge_eval.py $A --rag >> $LOG 2>&1 || { echo "ОШИБКА метрик:"; tail -5 $LOG; exit 1; }; tail -6 $LOG
if [ "$MODE" != "test" ]; then
  echo; echo "== обычный судья (верно/частично)"
  REUSE=$(ls $R/*_judged_gpt-4.1-mini.csv 2>/dev/null | tr '\n' ' ')
  JUDGE_MODEL=gpt-4.1-mini $PY eval/judge_eval.py $A --out ${A%.csv}_judged_gpt-4.1-mini.csv --reuse $REUSE >> $LOG 2>&1
  tail -9 $LOG | grep -v таблица
fi
J=${A%.csv}_judged_gpt-4.1-mini.csv; [ "$MODE" = "test" ] && J=""
echo; echo "== MLflow"
QONUNCHI_MLFLOW_DIR=$Q OPENAI_MODEL=$M OPENAI_KW_MODEL=gpt-4.1-mini JUDGE_MODEL=${JUDGE_MODEL:-gpt-4.1-mini} \
  $PY eval/track.py --answers $A --rag ${A%.csv}_rag.csv ${J:+--judged $J} --mode $MODE --note "${NOTE:-}" \
  2>>$LOG | tail -1 || echo "MLflow: не записано (см. лог)"
echo; echo "ГОТОВО ($MODE)"
