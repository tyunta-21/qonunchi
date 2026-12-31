#!/bin/bash
# Полный прогон LEX_100 (Mac, ключ в ~/Projects/qonunchi/.env): ответы бота, метрики RAG, судья, запись в MLflow.
#   REF=main bash eval/run_lex.sh            — 100 вопросов, ~1.1 млн mini-токенов, ~15 минут
# То же, что run_rag.sh full, но прерванный прогон продолжается той же командой: готовое второй раз не оплачивается.
# REF — ветка или коммит, код которого проверяем. Код берётся в новую временную папку, рабочая папка не меняется.
set -e
Q=${QDIR:-$HOME/Projects/qonunchi}; M=${OPENAI_MODEL:-gpt-5.4-mini}; JM=gpt-4.1-mini
[ -d "$Q/data" ] && [ -e "$Q/.env" ] || { echo "нет $Q/data или $Q/.env: задайте QDIR=папка_с_данными"; exit 1; }
[ -e "$Q/eval/lex100_graded.csv" ] || { echo "нет $Q/eval/lex100_graded.csv: без него судья не работает"; exit 1; }
B=$(mktemp -d /tmp/qlex.XXXXXX); trap 'rm -rf "$B"' EXIT
git init -q "$B"; cd "$B"
git fetch -q --depth 1 https://github.com/tyunta-21/qonunchi.git "${REF:-main}"; git checkout -q FETCH_HEAD
rm -rf data; ln -s "$Q/data" data; ln -s "$Q/.env" .env; ln -s "$Q/.venv" .venv
cp "$Q/eval/lex100_graded.csv" eval/
PY=.venv/bin/python
PF=$($PY -c "import sqlite3;print(sqlite3.connect('data/passages.db').execute(\"select v from meta where k='format'\").fetchone()[0])" 2>/dev/null || echo 0)
[ "$PF" = "$(grep -m1 '^FORMAT' build_passages.py | cut -d'"' -f2)" ] || { echo "строю индекс отрывков (1–3 мин)…"; $PY build_passages.py data/laws.db | tail -1; }
V=$(grep -m1 PIPELINE_VERSION app/rag_api.py | cut -d'"' -f2); R=$Q/eval/runs
mkdir -p "$R" "$Q/logs"
A=$R/answers_${V}_${M}_rag.csv; RAG=${A%.csv}_rag.csv; J=${A%.csv}_judged_$JM.csv; DONE=${A%.csv}.done
LOG=$Q/logs/lex_$(date +%Y%m%d_%H%M).log
export OPENAI_MODEL=$M OPENAI_KW_MODEL=gpt-4.1-mini JUDGE_MODEL=$JM PYTHONUNBUFFERED=1
again() { echo; echo "НЕ ГОТОВО ($1): запустите ту же команду ещё раз, готовое не пересчитывается"; exit 3; }
echo "версия $V, модель $M, лог $LOG"
WAKE=""; command -v caffeinate >/dev/null && WAKE="caffeinate -i"   # чтобы Mac не уснул посреди прогона

echo; echo "== ответы бота"
set +e
$WAKE $PY eval/answer_eval.py eval/lex100_answers.csv --resume --out "$A" ${LIMIT:+--limit $LIMIT} 2>&1 | tee -a "$LOG" \
  | grep --line-buffered -E '^(готово раньше|ответов|ссылки|верн|лишние|номер|отказ|токены|НЕ ГОТОВО|Этот прогон|Нужен|[0-9]+ сбоев)|0 (ok|NO) |ОШИБКА|Error'
RC=${PIPESTATUS[0]}; set -e
[ "$RC" = 0 ] || again "ответы бота, код $RC"

echo; echo "== метрики RAG"
if [ -s "$RAG" ]; then echo "уже посчитаны"
else
  $PY eval/judge_eval.py "$A" --rag --out "$RAG.tmp" > "$LOG.rag" 2>&1 || { tail -5 "$LOG.rag"; again "метрики RAG"; }
  cat "$LOG.rag" >> "$LOG"; tail -6 "$LOG.rag" | grep -v таблица
  if grep -q "сбоев" "$LOG.rag"; then rm -f "$RAG.tmp" "$LOG.rag"; again "сбои в метриках RAG"; fi
  mv "$RAG.tmp" "$RAG"; rm -f "$LOG.rag"
fi

echo; echo "== судья"
# в --reuse попадает и свой прошлый файл: повтор спрашивает судью только о сбойных ответах
$PY eval/judge_eval.py "$A" --out "$J" --reuse "$R"/*_judged_$JM.csv > "$LOG.judge" 2>&1 || { tail -5 "$LOG.judge"; again "судья"; }
cat "$LOG.judge" >> "$LOG"; tail -9 "$LOG.judge" | grep -v таблица
if grep -q "^error " "$LOG.judge"; then rm -f "$LOG.judge"; again "сбои судьи"; fi
rm -f "$LOG.judge"

echo; echo "== MLflow"
if [ -e "$DONE" ]; then echo "уже записано"
else
  QONUNCHI_MLFLOW_DIR=$Q $PY eval/track.py --answers "$A" --rag "$RAG" --judged "$J" --mode full --note "${NOTE:-}" \
    2>>"$LOG" | tail -1 || echo "MLflow: не записано (см. лог)"
  touch "$DONE"
fi
echo; echo "ГОТОВО"
