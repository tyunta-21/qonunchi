#!/usr/bin/env bash
# Запуск: bash tools/lexuz/start_download.sh
# Качает на узбекском все виды документов, кроме законов, кодексов и Конституции (для них см. README).
# Повторный запуск продолжает по сохранённому прогрессу.
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT_PATH="$SCRIPT_DIR/$(basename "$0")"
cd "$SCRIPT_DIR"

# Не даём Mac заснуть во время всей работы скрипта, включая паузы между повторами.
if [ "${1:-}" != "--caffeinated" ] && command -v caffeinate >/dev/null 2>&1; then
  exec caffeinate -i bash "$SCRIPT_PATH" --caffeinated
fi

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1; then
    PY="$c"
    break
  fi
done
[ -n "$PY" ] || { echo "Python 3.10 или новее не найден. Установи Python с python.org."; exit 1; }

"$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' || {
  echo "Нужен Python 3.10 или новее."; exit 1;
}

[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q --disable-pip-version-check requests

export LEX_FORMS=rest LEX_UZ_ONLY=1
mkdir -p data raw

echo "Этап 1: собираю список документов. Прогресс сохраняется после каждой страницы."
until [ -f data/documents_list.json ]; do
  .venv/bin/python lexuz.py list data || {
    echo "Ошибка списка. Через 60 секунд продолжу с сохранённой страницы."
    sleep 60
  }
done

echo
echo "Этап 2: скачиваю узбекские документы. Прогресс сохраняется по каждому документу."
until .venv/bin/python lexuz.py fetch data raw; do
  echo "Есть документы с временными ошибками. Через 60 секунд повторю только незавершённые."
  sleep 60
done

echo
echo "ЗАГРУЗКА ЗАВЕРШЕНА."
echo "Результат: tools/lexuz/data/docs/uz/"
echo "Проверь fetch_progress.json и fetch_errors.jsonl."
