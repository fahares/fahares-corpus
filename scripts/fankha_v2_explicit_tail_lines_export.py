#!/usr/bin/env python3
"""A copy's explicit on the site that still carries the cataloguer's line after it (fahares backlog item 58, step 14.160
left these): the scope of the copy («جلد 2»، «از اول سوره مریم تا آخر قرآن»), what it holds («شامل غزلیات و رباعیات»)
or a remark, on the next line, or on the same line after the quotation. Parser v2 ends the explicit before it.

Step 14.160 cut a tail only where the whole of it read as a note, and only where v2 had it in another column. Here
the explicit is read line by line: the lines after the one where v2's explicit ends are cut from the last one back,
as long as each is a note, so a second explicit, a verse or a colophon before them stays. A line is a note when:
  - it is no quotation (it does not open with «, (, a digit, «بسم», «الحمد», ×, …, has no «××» near its start, and
    is no labelled part such as «انجام ترجمه: …» or «کاتب: …»), and
  - v2 has it in another column of the copy (scope, description, notes …) and it reads as a note (is_note of
    step 14.160) and not as a colophon or a running sentence («و …»، «تمت»، «الحمد»، «کتبه» …), or it opens as a scope or holdings line does («جلد»، «ج 2»، «از اول/ابتدای …»، «شامل»، «فقط» …).
A tail on the explicit's own line is cut the same way when it is the whole rest of the line and begins where the
quotation ends: after «.», «»» or «)», or after an ellipsis, which stays with the explicit.
The cut text becomes an editorial note of the copy, unless metadata holds it already, and metadata's explicits list
follows the column, so nothing leaves the copy's page. Left out: a reviewed correction (the report's `protected`), a
value changed since the report, an explicit also in text_excerpts, a metadata list that does not hold the column.

Input: a fankha_v2_db_compare.py report and json/fankha_v2. Output: a file for `fahares:rebuild-copies`.

    python3 scripts/fankha_v2_explicit_tail_lines_export.py --report DIR --out FILE [--db fahares_prod] [--step 14.x]
"""
import argparse
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fankha_v2_fill_columns_export import letters  # noqa: E402
from fankha_v2_ie_tail_export import cut, is_note, q  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
QUOTE = re.compile(r'^[\s.؛،:]*(?:«|\(|\[|\d|بسمله|بسم|الحمد|×|\.\.\.|…)')
# a labelled part of the copy («انجام ترجمه:», «آغاز دوم:», «کاتب:», «انجامه:»): text of the copy, or a column of its own
LABEL = re.compile(r'^[\s.؛،]*(?:آغاز|انجام|انجامه|کاتب|کا|تا|خط|رقم|ترقیمه|تاریخ|بیت|شعر|رباعی|قطعه)[^:\n]{0,30}:')
# the opening of a scope or holdings line
SCOPE = re.compile(r'^[\s.؛،]*(?:جلد|ج ?\d|جزء|جزو|دفتر|بخش|مجلد|از (?:اول|ابتدا|آغاز|اوایل|اواسط|اواخر|کتاب|باب|فصل|سوره|مقدمه)|'
                   r'شامل|مشتمل|فقط|تنها|کامل|ناقص|افتاده|تا (?:آخر|پایان|اواسط|اواخر)|برابر|همان|نسخه|تذکر|در فهرست)')


def v2_copies():
    """(volume, ordinal) -> v2 copies, from json/fankha_v2."""
    out = {}
    for f in sorted((ROOT / 'json' / 'fankha_v2').glob('fankha_vol_*.json')):
        d = json.loads(f.read_text(encoding='utf-8'))
        for w in d['works']:
            out[(d['volume'], w['key']['ordinal'])] = w['copies']
    return out


def v2_rest(copies, label):
    """The letters of the v2 copy the report row names, but its explicit and its text: where v2 put the tail."""
    m = re.match(r'v(\d+)-(\d+) .*› (.*)$', label)
    if not m:
        return ''
    want = letters(m.group(3))
    for c in copies.get((int(m.group(1)), int(m.group(2))), []):
        if letters(f"{c['city']}، {c['library']}، {c['shelfmark']}") == want:
            return letters(json.dumps({k: v for k, v in c.items() if k not in ('explicit', 'raw_text', 'provenance')}, ensure_ascii=False))
    return ''


# the end of a colophon or of the text, or a sentence running on («و …»): the quotation, not a note
COLOPHON = re.compile(r'(?:^و |الحمد|الحمدلله|(?<![\w])تمت?(?![\w])|تمام شد|اتمامه|صلى الله|صلی الله|بعون|کتبه|كتبه|حرره)')


def note_line(line, kept, rest):
    if QUOTE.match(line.strip()):
        return False
    t = line.strip(' .؛،:')
    if not t or QUOTE.match(t) or '××' in t[:80] or LABEL.match(t):
        return False
    norm = t.replace('ك', 'ک').replace('ي', 'ی')
    moved = len(letters(t)) >= 4 and letters(t)[:40] in rest
    return bool(SCOPE.match(norm)) or (moved and is_note(t, kept) and not COLOPHON.search(norm))


def new_value(site, v2, rest):
    """The explicit without the note lines after v2's, and the cut text; None when nothing is cut."""
    lines = site.split('\n')
    want = letters(v2)
    k = next((i for i in range(1, len(lines) + 1) if want in letters('\n'.join(lines[:i]))), None)
    if k is None:
        return None
    if any(l.strip() for l in lines[k:]):
        j = len(lines)
        while j > k and (not lines[j - 1].strip() or note_line(lines[j - 1], '\n'.join(lines[:j - 1]), rest)):
            j -= 1
        cut_lines = [l.strip() for l in lines[j:] if l.strip()]
        if not cut_lines:
            return None
        return '\n'.join(lines[:j]).rstrip(), cut_lines
    # the tail on the explicit's own line
    new = cut(site, v2)
    if not new or '\n' in site[len(new):]:
        return None
    tail = site[len(new):].strip()
    # only at a boundary: the quotation closed («.», «»», «)») or an ellipsis after it, never in a running sentence
    dots = re.match(r'^(\.\.\.|…)\s*', tail)
    if not dots and not re.search(r'[.!؟»)]$', new):
        return None
    if tail[dots.end() if dots else 0:].lstrip().startswith(('»', ')', ']')):
        return None
    if dots:
        new, tail = new + ' ' + dots.group(1), tail[dots.end():]
    if not note_line(tail, new, rest):
        return None
    return new, [tail.strip(' .؛،:')]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--report', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--db', default='fahares_prod')
    ap.add_argument('--step', default='')
    args = ap.parse_args()
    rows = [d for d in map(json.loads, open(Path(args.report) / 'diffs.jsonl', encoding='utf-8'))
            if d['table'] == 'Manuscript' and d['field'] == 'explicit_text'
            and d['category'] in ('trimmed', 'trimmed_inner') and not d['protected']]
    ids = sorted({int(d['id']) for d in rows})
    site = {}
    for i in range(0, len(ids), 500):
        part = ','.join(map(str, ids[i:i + 500]))
        for r in q(args.db, "select json_object('id', id, 'shelfmark', shelfmark, 'explicit_text', explicit_text, "
                            f"'metadata', metadata) from manuscripts where id in ({part})"):
            r['metadata'] = json.loads(r['metadata']) if isinstance(r['metadata'], str) else (r['metadata'] or {})
            site[r['id']] = r
    excerpts = {r['id'] for r in q(args.db, "select json_object('id', owner_id) from text_excerpts "
                                            "where owner_type = 'App\\\\Models\\\\Manuscript' and kind = 'explicit'")}
    copies = v2_copies()
    records, counts = [], Counter()
    for d in rows:
        rid = int(d['id'])
        s = site.get(rid)
        if not s or s['explicit_text'] != d['db']:
            counts['changed since the report'] += 1
            continue
        if rid in excerpts:
            counts['in text_excerpts'] += 1
            continue
        got = new_value(s['explicit_text'], d['v2'] or '', v2_rest(copies, d['label']))
        if not got:
            counts['no note to cut'] += 1
            continue
        new, notes_cut = got
        if len(letters(new)) < len(letters(d['v2'] or '')):
            counts['would cut into v2'] += 1
            continue
        meta = json.loads(json.dumps(s['metadata']))
        lst = meta.get('explicits') or []
        hit = [i for i, e in enumerate(lst) if isinstance(e, dict) and e.get('text') == s['explicit_text']]
        list_ok = not hit and lst and isinstance(lst[0], dict) and letters(lst[0].get('text') or '') == letters(new)
        if lst and len(hit) != 1 and not list_ok:
            counts['metadata list differs'] += 1
            continue
        if hit:
            meta['explicits'][hit[0]]['text'] = new
        notes = meta.get('editorial_notes') or []
        for note in notes_cut:
            if letters(note) and letters(note) not in letters(json.dumps(meta, ensure_ascii=False)):
                notes.append(note)
        meta['editorial_notes'] = notes
        changes = {'explicit_text': {'from': s['explicit_text'], 'to': new}}
        if meta != s['metadata']:
            changes['metadata'] = {'from': s['metadata'], 'to': meta}
        records.append({'table': 'manuscripts', 'id': rid, 'shelfmark': s['shelfmark'], 'category': 'rebuild',
                        'v2': d['label'].split(' ')[0], 'changes': changes})
        counts[f"cut {'lines' if chr(10) in s['explicit_text'][len(new):] else 'same line'} ({d['fate']})"] += 1
    Path(args.out).write_text(json.dumps({'source': f"a copy's explicit without the cataloguer's lines after v2's explicit ({args.report}), "
                                                    f"{date.today()}; fahares step {args.step}, backlog item 58",
                                          'records': records}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(len(records), 'copies', dict(counts))


if __name__ == '__main__':
    main()
