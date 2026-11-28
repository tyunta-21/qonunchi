#!/bin/bash
# Метрики faithfulness / answer relevancy / context precision на LEX_100 (Mac, ключ в ~/Downloads/qonunchi/.env).
#   bash eval/run_rag.sh test   — 5 вопросов: бот + метрики (~50k mini-токенов)
#   bash eval/run_rag.sh probe  — вопросы из IDS (по умолчанию 15): бот + метрики + судья (~0.15M mini-токенов)
#   bash eval/run_rag.sh full   — 100 вопросов: бот (~0.55M), метрики (~0.5M), обычный судья с --reuse
# Ветка: BRANCH=main bash eval/run_rag.sh full (по умолчанию complete-answers). Логи в ~/Downloads/qonunchi/logs/.
set -e
MODE=${1:-test}; Q=~/Downloads/qonunchi; R=$Q/eval/runs; B=/tmp/qbranch; M=${OPENAI_MODEL:-gpt-5.4-mini}
BR=${BRANCH:-complete-answers}
IDS=${IDS:-11,13,19,28,55,60,68,79,90,35,3,22,41,73,86}
mkdir -p $R $Q/logs
if [ ! -d $B/.git ]; then
  git clone -q https://github.com/tyunta-21/qonunchi.git $B
  rm -rf $B/data; ln -s $Q/data $B/data; ln -s $Q/.env $B/.env; ln -s $Q/.venv $B/.venv
fi
cd $B; git fetch -q origin $BR && git checkout -q FETCH_HEAD
cp $Q/eval/lex100_graded.csv eval/ 2>/dev/null || true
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
echo; echo "ГОТОВО ($MODE)"
