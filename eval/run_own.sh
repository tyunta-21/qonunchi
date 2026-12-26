#!/bin/bash
# Ответы бота на своих 287 вопросах (Mac, ключ в ~/Projects/qonunchi/.env). Только бот: без метрик RAG и судьи.
#   REF=main bash eval/run_own.sh            — все вопросы (~2 млн mini-токенов, 30–40 минут)
#   REF=main IDS=compound,q023 bash eval/run_own.sh   — только составные вопросы и q023 (отдельный файл ..._part.csv)
# Прервалось — запустить ту же команду: готовые ответы не переспрашиваются. Предел токенов за сутки: MAX_TOKENS.
# REF — ветка или коммит, код которого проверяем. Код берётся в новую временную папку, рабочая папка не меняется.
set -e
Q=${QDIR:-$HOME/Projects/qonunchi}; M=${OPENAI_MODEL:-gpt-5.4-mini}
[ -d "$Q/data" ] && [ -e "$Q/.env" ] || { echo "нет $Q/data или $Q/.env: задайте QDIR=папка_с_данными"; exit 1; }
B=$(mktemp -d /tmp/qown.XXXXXX); trap 'rm -rf "$B"' EXIT
git init -q "$B"; cd "$B"
git fetch -q --depth 1 https://github.com/tyunta-21/qonunchi.git "${REF:-main}"; git checkout -q FETCH_HEAD
rm -rf data; ln -s "$Q/data" data; ln -s "$Q/.env" .env; ln -s "$Q/.venv" .venv
PY=.venv/bin/python
PF=$($PY -c "import sqlite3;print(sqlite3.connect('data/passages.db').execute(\"select v from meta where k='format'\").fetchone()[0])" 2>/dev/null || echo 0)
[ "$PF" = "$(grep -m1 '^FORMAT' build_passages.py | cut -d'"' -f2)" ] || { echo "строю индекс отрывков (1–3 мин)…"; $PY build_passages.py data/laws.db | tail -1; }
V=$(grep -m1 PIPELINE_VERSION app/rag_api.py | cut -d'"' -f2)
mkdir -p "$Q/eval/runs" "$Q/logs"
OUT=$Q/eval/runs/own287_${V}_$M${IDS:+_part}.csv; LOG=$Q/logs/own287_$(date +%Y%m%d_%H%M).log
echo "версия $V, модель $M"; echo "ответы: $OUT"; echo "лог: $LOG"
WAKE=""; command -v caffeinate >/dev/null && WAKE="caffeinate -i"   # чтобы Mac не уснул посреди прогона
set +e
OPENAI_MODEL=$M OPENAI_KW_MODEL=gpt-4.1-mini PYTHONUNBUFFERED=1 $WAKE $PY eval/own_eval.py --out "$OUT" \
  --max-tokens "${MAX_TOKENS:-2300000}" ${LIMIT:+--limit $LIMIT} ${IDS:+--ids "$IDS"} 2>&1 | tee "$LOG"
exit ${PIPESTATUS[0]}
