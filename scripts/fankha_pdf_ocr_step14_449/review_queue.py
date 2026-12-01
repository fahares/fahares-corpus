"""The leftovers of the Fankha OCR check (backlog item 124) as one file for the panel's review queue (fahares step 14.487).

Run from fahares-sources/fankha/pdf-check:
    python3 -I <corpus>/scripts/fankha_pdf_ocr_step14_449/review_queue.py <corpus> <fahares>/database/data/fankha_ocr_review_step14_487.json

- words: the 2,251 «unsure» verdicts of judge/final.tsv (reconciliations/fankha_ocr_unsure_step14_449.tsv), each with the
  text's word, the printed word in the text's spelling (judge/apply.py form()), and up to 30 characters of the text on
  each side, from the text the check read (e71cd0b^);
- headings: the 139 words of heading lines (●) left in step 14.449 (judge/heading_kept.json), grouped by the pair of
  words, since 88 of them are one pair («هیئت» → «هیأت»);
- names: reconciliations/fankha_ocr_names_review_step14_451.tsv, without the five DROPPED rows (settled with the page
  image in step 14.451: the print has «ج»);
- shelfmarks: reconciliations/fankha_ocr_shelfmark_taken_step14_452.tsv.
"""
import collections
import csv
import json
import re
import subprocess
import sys

corpus, out = sys.argv[1], sys.argv[2]
items = {x['id']: x for x in json.load(open('judge/items.json'))}
final = list(csv.DictReader(open('judge/final.tsv'), delimiter='\t'))
src = open('judge/apply.py').read()
ns = {'re': re}
exec(src[src.index('def form'):src.index('import difflib')], ns)
form = ns['form']
texts = {v: subprocess.run(['git', '-C', corpus, 'show', f'e71cd0b^:text/fankha/fankha_vol_{v:02d}.txt'],
                           capture_output=True, text=True, check=True).stdout for v in range(1, 35)}


def around(t, a, b):
    ls = t.rfind('\n', 0, a) + 1
    le = t.find('\n', b)
    le = len(t) if le < 0 else le
    return t[max(ls, a - 30):a], t[b:min(le, b + 30)]


words = []
for r in final:
    if r['verdict'] != 'UNSURE':
        continue
    x = items[r['id']]
    t = texts[x['vol']]
    a, b = x['tpos']
    if t[a:b] != x['traw']:
        print('moved', r['id'], file=sys.stderr)
        continue
    left, right = around(t, a, b)
    words.append({'id': r['id'], 'vol': x['vol'], 'page': x['page'], 'text': x['traw'], 'print': form(x['traw'], x['praw']),
                  'print_raw': x['praw'], 'left': left, 'right': right, 'why': r['why']})

groups = collections.OrderedDict()
for h in sorted(json.load(open('judge/heading_kept.json')), key=lambda h: (h['vol'], h['page'])):
    groups.setdefault((h['old'], h['new']), []).append({'vol': h['vol'], 'page': h['page'], 'line': h['line']})
headings = [{'text': o, 'print': n, 'places': p} for (o, n), p in groups.items()]

R = corpus + '/reconciliations/'
names = [r for r in csv.DictReader(open(R + 'fankha_ocr_names_review_step14_451.tsv'), delimiter='\t') if r['verdict'] != 'DROPPED']
for r in names:
    r['site_id'] = int(r['site_id'])
    r['person_id'] = int(r['person_id']) if r['person_id'] else None
shelfmarks = list(csv.DictReader(open(R + 'fankha_ocr_shelfmark_taken_step14_452.tsv'), delimiter='\t'))
for r in shelfmarks:
    r['site_id'] = int(r['site_id'])
    r['other_site_id'] = int(r['other_site_id']) if r['other_site_id'] else None

json.dump({'step': '14.487', 'words': words, 'headings': headings, 'names': names, 'shelfmarks': shelfmarks},
          open(out, 'w'), ensure_ascii=False, indent=0)
print('words', len(words), 'heading pairs', len(headings), sum(len(h['places']) for h in headings), 'names', len(names), 'shelfmarks', len(shelfmarks))
