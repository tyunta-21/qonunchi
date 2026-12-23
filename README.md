# Qonunchi — сайт законов Узбекистана с ИИ-помощником

**Demo:** [case study](https://tyunta-21.github.io/qonunchi/) · [live assistant](https://13-210-103-30.sslip.io/uz/assistant)

Что есть на сайте:

- **Главная**: поиск, Конституция и все кодексы, новые законы.
- **Документы**: каталог с фильтрами (вид, действует или утратил силу, год).
- **Поиск** по тексту всех статей с подсветкой найденных слов.
- **Страница документа**: полный текст по статьям, содержание сбоку, поиск внутри документа, переключение узбекский/русский, ссылка на оригинал на lex.uz.
- **ИИ-помощник**: кнопка на каждой странице и отдельная страница. Отвечает только по найденным статьям, ставит ссылки [1], [2] на эти статьи и пишет предупреждение, что это не юридическая консультация.
- Два языка: узбекский (латиница) и русский.

## Как запустить у себя на компьютере

Нужен Python 3.10 или новее (https://www.python.org/downloads/, при установке на Windows поставьте галочку «Add Python to PATH»).

1. Скачайте папку `qonunchi` целиком (вместе с `data/laws.db`).
2. Windows: дважды щёлкните `start.bat`. Mac/Linux: в терминале `bash start.sh`.
3. Откройте в браузере http://localhost:8000

Без ключа помощник работает в **тестовом режиме**: показывает, какие статьи он нашёл, но сам ответ не пишет.

## Как подключить ChatGPT (ключ OpenAI)

1. Зайдите на https://platform.openai.com, пополните баланс (Billing) и создайте ключ (API keys).
2. В папке `qonunchi` скопируйте файл `.env.example` и назовите копию `.env`.
3. Откройте `.env` блокнотом и впишите ключ после `OPENAI_API_KEY=` (без пробелов и кавычек).
4. Перезапустите сайт. В помощнике пропадёт жёлтая надпись «Тестовый режим».

Ключ храните только в файле `.env`. Никому его не присылайте, в том числе в чат.

Сколько это стоит: на один вопрос уходит примерно 4–6 тысяч токенов (найденные статьи плюс ответ). На модели `gpt-4.1-mini` это доли цента за вопрос. Модель можно сменить строкой `OPENAI_MODEL=` в `.env`, если в вашем кабинете OpenAI есть более новая или более дешёвая.

Чтобы перейти на Claude: в `.env` поставьте `AI_PROVIDER=claude` и `ANTHROPIC_API_KEY=...`.

## Как обновить базу законов

База сама не обновляется. Скачиватель lex.uz лежит в `tools/lexuz/`; скачанные данные в git не попадают.

Добавить новые указы, постановления и другие акты (на узбекском, без законов и кодексов):

```
bash tools/lexuz/start_download.sh
.venv/bin/python merge_and_build.py tools/lexuz/data data/laws.db
```

Полная загрузка идёт больше 11 часов, её можно прервать и запустить снова. Готовый список `documents_list.json` и уже
скачанные документы повторно не запрашиваются. `merge_and_build.py` только добавляет документы, которых нет в базе:
изменённые и утратившие силу акты он не обновляет.

Законы, кодексы и Конституция (узбекский и русский) скачиваются в отдельную папку:

```
python3 -m venv tools/lexuz/.venv && tools/lexuz/.venv/bin/pip install requests
tools/lexuz/.venv/bin/python tools/lexuz/lexuz.py list tools/lexuz/data_laws
tools/lexuz/.venv/bin/python tools/lexuz/lexuz.py fetch tools/lexuz/data_laws tools/lexuz/raw_laws
python3 tools/lexuz/build_articles.py tools/lexuz/data_laws
```

Собрать базу с нуля: сначала законы командой `python build_db.py tools/lexuz/data_laws data/laws_new.db`, затем
остальные акты командой `python merge_and_build.py tools/lexuz/data data/laws_new.db`. После изменения базы заново
постройте смысловой индекс (ниже) и отрывки: `python build_passages.py data/laws.db`.

## Смысловой поиск (необязательно, без ключей)

Кроме поиска по словам, помощник ищет статьи по смыслу (модель multilingual-e5-small, ~120 МБ, работает на обычном
процессоре, ключ не нужен). Один раз после сборки базы:

```
pip install fastembed numpy
python build_embeddings.py data/laws.db
```

Это ~30 минут на язык. Появятся файлы `data/emb_uz.npy`, `data/emb_ru.npy`. Без них поиск работает как раньше,
только по словам. Отключить: `SEMANTIC=0` в `.env`.

## Как выложить в интернет (потом)

Самый дешёвый вариант — маленький VPS за 4–6 $ в месяц (Hetzner, DigitalOcean, местные хостинги): там запускается `start.sh` или `Dockerfile`. Подойдут и Render / Railway (через Dockerfile). Ключ задаётся там в настройках как переменная `OPENAI_API_KEY`, а не в файле.

## RAG API для тестировщиков (/v1)

Сделано по ТЗ «RAG API — test spetsifikatsiyasi (lex.uz)».

- `POST /v1/rag/batch` — 1–10 вопросов (11 и больше → 400), `GET /v1/rag/batch/{batch_id}`, `POST /v1/rag/query`, `GET /v1/meta`, `GET /v1/health`.
- Доступ: заголовок `Authorization: Bearer <ключ>`. Ключи задаются в `.env` строкой `RAG_API_KEYS=`.
- Вопросы на узбекской латинице, кириллице и по-русски (язык определяется сам). Ответ на языке вопроса.
- В каждом ответе: `answer` со ссылками [n], `citations` (doc_id `lex:<номер>`, url, статья, часть, дата редакции, статус, дословная цитата, chunk_id), `contexts` top-k с `retrieval_score` и `rerank_score`, `no_answer`, `status`/`error`, `timing`, `usage`, `system`.
- Ищутся только действующие акты. Акты «о внесении изменений» понижаются в выдаче.
- Тот же `batch_id` с тем же содержимым → сохранённый ответ; с другим содержимым → 409. Дольше 110 с → 202, затем GET. Больше 5 запросов в секунду на ключ → 429 + Retry-After.
- `temperature=0` и `seed` передаются модели; переписанный ИИ поисковый запрос кэшируется, поэтому повторный вопрос даёт те же источники.

Проверка метрик (Hit@5, MRR, no-answer, выдуманные и устаревшие ссылки, латентность):

```
python eval/run_eval.py eval/sample_testset.csv --url http://localhost:8000 --key ВАШ_КЛЮЧ
```

Формат CSV как в ТЗ (раздел 6). `eval/sample_testset.csv` — пример на 10 вопросов, туда можно вписать все 100.

## Устройство (для программиста)

- `build_db.py` — собирает `articles_{ru,uz}.jsonl` или JSON из `docs/{ru,uz}` в SQLite с полнотекстовым поиском FTS5.
- `tools/lexuz/` — скачивание с lex.uz (`lexuz.py`, `start_download.sh`) и подготовка законов к сборке (`build_articles.py`).
- `app/main.py` — сайт (FastAPI + шаблоны Jinja2), `/api/chat` — ИИ-помощник.
- `app/db.py` — каталог, поиск, подбор статей для бота.
- `app/llm.py` — подключение к OpenAI / Claude / тестовый режим. Сначала ИИ переводит бытовой вопрос в юридические слова для поиска, затем отвечает по найденным статьям.
- `app/rag_api.py` — RAG API /v1, `app/translit.py` — определение языка и кириллица → латиница.
- `eval/run_eval.py` — прогон тестового набора и метрики.
- Ограничение: `CHAT_LIMIT_PER_HOUR` вопросов в час с одного адреса.

## Учёт прогонов оценки в MLflow

Каждый прогон оценки (версия конвейера, модели, настройки поиска, балл судьи, верная статья, лишние отказы,
faithfulness, Hit@5…) можно сохранять в MLflow, чтобы сравнивать версии в одной таблице, а не вести их руками.
Всё локально: файл `mlflow.db` и папка `mlartifacts/` (в git не попадают), сервер и токены ИИ не нужны.

```
pip install -r requirements-eval.txt
python eval/track.py --answers eval/runs/answers.csv --judged eval/runs/answers_judged.csv \
    --rag eval/runs/answers_rag.csv --mode full --note "что меняли"
python eval/track.py --retrieval eval/lex100_retrieval.csv --note "поиск"   # только поиск, без ключа
mlflow ui --backend-store-uri sqlite:///mlflow.db                            # http://127.0.0.1:5000
```

`eval/run_rag.sh` записывает итог в MLflow сам, если mlflow установлен.
