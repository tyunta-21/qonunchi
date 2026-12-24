#!/bin/bash
# Оценка готовых ответов на своих 287 вопросах (Mac): метрики RAG, затем судья, затем запись в MLflow.
#   REF=main bash eval/run_own_judge.sh      — файл ответов уже должен лежать в eval/runs (его пишет run_own.sh)
# Повторный запуск не платит за готовое: метрики не пересчитываются, если их файл есть; судья оценивает только недостающее.
# Код берётся в новую временную папку, рабочая папка не меняется.
set -e
Q=${QDIR:-$HOME/Projects/qonunchi}; M=${OPENAI_MODEL:-gpt-5.4-mini}; V=${VERSION:-0.3.18}
export JUDGE_MODEL=${JUDGE_MODEL:-gpt-4.1-mini}
A=$Q/eval/runs/own287_${V}_$M.csv
[ -e "$A" ] || { echo "нет файла ответов $A: сначала eval/run_own.sh"; exit 1; }
B=$(mktemp -d /tmp/qown.XXXXXX); trap 'rm -rf "$B"' EXIT
git init -q "$B"; cd "$B"
git fetch -q --depth 1 https://github.com/tyunta-21/qonunchi.git "${REF:-main}"; git checkout -q FETCH_HEAD
rm -rf data; ln -s "$Q/data" data; ln -s "$Q/.env" .env; ln -s "$Q/.venv" .venv
PY=.venv/bin/python; R=${A%.csv}_rag.csv; J=${A%.csv}_judged_$JUDGE_MODEL.csv
mkdir -p "$Q/logs"; LOG=$Q/logs/own287_judge_$(date +%Y%m%d_%H%M).log
echo "== метрики RAG (лог $LOG)"
if [ -s "$R" ]; then echo "уже посчитаны: $R"
else $PY eval/judge_eval.py "$A" --rag --out "$R" >> "$LOG" 2>&1 || { tail -5 "$LOG"; exit 1; }; tail -6 "$LOG"; fi
echo; echo "== судья"
set +e; $PY eval/own_judge.py "$A" --out "$J" 2>&1 | tee -a "$LOG"; RC=${PIPESTATUS[0]}; set -e
[ "$RC" = 0 ] || { echo "НЕ ГОТОВО: запустите ту же команду ещё раз"; exit "$RC"; }
echo; echo "== MLflow"
MLFLOW_EXPERIMENT_NAME=qonunchi-own287 QONUNCHI_MLFLOW_DIR=$Q OPENAI_MODEL=$M OPENAI_KW_MODEL=gpt-4.1-mini \
  $PY eval/track.py --answers "$A" --rag "$R" --judged "$J" --testset own287 --mode own287 2>>"$LOG" | tail -1 \
  || echo "MLflow: не записано (см. лог)"
echo; echo "ГОТОВО"
