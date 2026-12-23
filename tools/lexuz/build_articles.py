#!/usr/bin/env python3
"""Собирает все статьи в один файл на язык: data/articles_ru.jsonl, data/articles_uz.jsonl
Одна строка = одна статья с метаданными закона и разбивкой на части (qism).
Поля подогнаны под ТЗ RAG API (spec/rag_api_spec.pdf): doc_id вида lex:<номер>, article,
parts[], edition_date, doc_status, chunk_id."""
import json, os, sys, glob, re, datetime
out = sys.argv[1]
snapshot = sys.argv[2] if len(sys.argv) > 2 else datetime.date.today().isoformat()

def iso(d):
    if not d: return None
    m = re.match(r'(\d\d)\.(\d\d)\.(\d{4})', d)
    return f'{m.group(3)}-{m.group(2)}-{m.group(1)}' if m else None

def status(m):
    w = (m.get('status_warning') or '').lower()
    if not w: return 'amalda'
    if 'утрат' in w or 'kuchini' in w or 'кучини' in w: return 'kuchini_yoqotgan'
    if 'редакц' in w or 'tahrir' in w or 'таҳрир' in w: return 'yangi_tahrirda'   # заменён новой редакцией
    if 'кучга кир' in w or 'kuchga kir' in w or 'вступ' in w: return 'kuchga_kirmagan'
    return 'nomalum'

FORM_CODE = {'Конституция': 'konstitutsiya', 'Кодекс': 'kodeks', 'Закон': 'qonun'}
stats = {}
for lg in ('ru', 'uz'):
    n = 0
    with open(os.path.join(out, f'articles_{lg}.jsonl'), 'w') as f:
        for fn in sorted(glob.glob(os.path.join(out, 'docs', lg, '*.json'))):
            d = json.load(open(fn)); m = d['meta']
            uz_id = m.get('uz_doc_id', m['doc_id'])
            for k, a in enumerate(d['articles']):
                text = a['text'].strip()
                if not text: continue
                art = a['article']
                art_label = (f'{art}-modda' if art else None)
                base = f"lex:{uz_id}#{lg}#" + (f'art-{art}' if art else f'intro-{k}')
                lines = [x for x in text.split('\n') if x.strip() and not x.startswith('[Примечание:')]
                parts = [{'part': f'{i}-qism', 'chunk_id': f'{base}#p{i}', 'text': x} for i, x in enumerate(lines, 1)]
                rec = {'chunk_id': base, 'lang': lg, 'script': m.get('script'),
                       'doc_id': f'lex:{uz_id}', 'lex_page_id': m['doc_id'],
                       'doc_type': FORM_CODE.get(m.get('form'), m.get('form')),
                       'doc_title': m.get('title'), 'doc_number': m.get('number'),
                       'adoption_date': iso(m.get('date')), 'edition_date': iso(m.get('effective_date')),
                       'doc_status': status(m), 'status_warning': m.get('status_warning'),
                       'amending_act': m.get('amending_act'),
                       'article': art_label, 'article_num': art, 'heading': a['heading'], 'chapter': a['chapter'],
                       'url': a['url'], 'text': text, 'parts': parts, 'lex_snapshot_date': snapshot}
                f.write(json.dumps(rec, ensure_ascii=False) + '\n'); n += 1
    stats[lg] = n
json.dump({'lex_snapshot_date': snapshot, 'articles': stats}, open(os.path.join(out, 'snapshot.json'), 'w'), ensure_ascii=False, indent=1)
print(stats)
