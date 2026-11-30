#!/usr/bin/env python3
"""The author lines still at the head of a work's description on the site (fahares backlog item 10, step 14.489).

Fankha prints each author of a work on a line of its own, with a transliteration line under it. Steps 14.8 to 14.118
took the work's missing author out of its description; what is left, found on the site by a description whose second
line is Latin letters only, was judged entry by entry against the Fankha text (source_entries.entry_text):

- SECOND: a second author line after the work's author (two people of one work: «مکاتبات الکاتبی و الطوسی»,
  «طب کیمیاوی» of Paracelsus and Crollius, a translator Fankha lists as a second author). Parser v2 reads these into
  the description too, so v2 is no guide here: the line is a second author.
- TRIM: the work's own author, whom author_name already names, or the end of the author's dates that a line break
  split off («1103. ؟ قمری»), with its transliteration.
- AUTHOR: a work with no author: the line names it («؟ابن خباز», «عبدالله بن فودیو؟»).
- The four whose second line is a title in a European language («پایان نامه است به انگلیسی به نام: …») are no
  author lines and are left out.

A description that was the author line and nothing more becomes empty (null), unless the site lost the entry's text
after it: then it is parser v2's description of the entry (V2_TEXT). Otherwise the description loses the N lines that are not blank at its head and the blank lines after them; the rest stays as
the site has it. The name is the line without its dates and transliteration; its century is the Hijri century of the
death year («597 - 672 قمری» → 7, «ق 13 قمری» → 13); dates in «میلادی» give none. A «؟» before or after the name
is the author's certainty. For `php artisan works:lift-description-authors`.

    python3 scripts/fankha_description_author_lines_export.py --out FILE [--db fahares_prod]
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fankha_v2_ie_tail_export import q  # noqa: E402
from fankha_v2_leading_author_export import bare  # noqa: E402

SECOND = [773, 12001, 27706, 34938, 34941, 35853, 36059, 44258, 44377, 44378, 44379, 44380, 44381, 44382, 44383,
          53026, 54095, 54298, 54907, 55869, 62211, 63291, 63292, 63293, 63294, 63295, 63296, 63297, 64179, 64964,
          66418, 66597, 67131]
# work id -> lines to drop, where it is not two (the name line and its transliteration)
TRIM = {6234: 3, 6237: 2, 33532: 2, 45001: 2, 62646: 2, 6724: 2, 19260: 2, 29035: 2, 29181: 2, 29523: 2, 33787: 2,
        35108: 2, 36253: 2, 39781: 2, 39924: 2, 61633: 2, 64310: 2, 69560: 2}
AUTHOR = [33833, 39888, 44111]
# the rest of the description where the site lost it: v1 cut «[برای شناختن سراینده به الذریعه [قسم اول، جزء نهم، ص 83]»
REST = {29035: '[برای شناختن سراینده به الذریعه [قسم اول، جزء نهم، ص 83] رجوع شود.]'}
# a description that was the author line and nothing more, where the entry has its text: parser v2's (volume, ordinal)
V2_TEXT = {39781: (19, 1764), 64310: (31, 1783)}


def drop(description, n):
    lines = description.split('\n')
    i = seen = 0
    while i < len(lines) and seen < n:
        seen += bool(lines[i].strip())
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    return '\n'.join(lines[i:])


def v2_text(volume, ordinal):
    works = json.loads((Path(__file__).resolve().parent.parent / 'json' / 'fankha_v2' / f'fankha_vol_{volume:02d}.json').read_text(encoding='utf-8'))['works']
    return next(w['description'] for w in works if w['key']['ordinal'] == ordinal)


def person(line):
    """The name, the Hijri century of its dates and its hedge, from an author line."""
    head = line.strip()
    hedge = None
    if head.startswith('؟') or head.endswith('؟'):
        hedge, head = '؟', head.strip('؟ ')
    name = re.sub(r'[،\s]*-?\s*(?:قرن|ق)\s*\d*\s*ق?\s*$', '', bare(head))
    name = re.sub(r'\s+،', '،', name).strip(' ،-')
    century = None
    if 'میلادی' not in head:
        m = re.search(r'(?:ق|قرن)\s*(\d{1,2})(?!\d)', head)
        years = [int(y) for y in re.findall(r'(?<!\d)(\d{3,4})(?!\d)', head)]
        if m:
            century = int(m.group(1))
        elif years:
            century = (years[-1] - 1) // 100 + 1
    return {'name': name, 'century': century, 'hedge': hedge}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--db', default='fahares_prod')
    args = ap.parse_args()
    ids = SECOND + list(TRIM) + AUTHOR
    rows = {r['id']: r for r in q(args.db, "select json_object('id', id, 'slug', slug, 'description', description, 'author_name', author_name) "
                                           f"from works where id in ({','.join(map(str, ids))})")}
    out = []
    for wid in ids:
        r = rows[wid]
        d = r['description']
        first = next(l for l in d.split('\n') if l.strip())
        action = 'second_author' if wid in SECOND else 'author' if wid in AUTHOR else 'trim'
        to = REST.get(wid) or (v2_text(*V2_TEXT[wid]) if wid in V2_TEXT else drop(d, TRIM.get(wid, 2))) or None
        item = {'work_slug': r['slug'], 'id': wid, 'v2': re.search(r'(v\d+-\d+)$', r['slug']).group(1), 'action': action,
                'description': {'from': d, 'to': to}}
        if action != 'trim':
            item['person'] = person(first)
        out.append(item)
        print(wid, action, item.get('person'), '|', (to or '-')[:60].replace('\n', ' ⏎ '))
    Path(args.out).write_text(json.dumps({'source': f'author lines at the head of works\' descriptions, judged against the Fankha text; {date.today()}; '
                                                    'fahares step 14.489, backlog item 10', 'works': out}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(len(out), 'works')


if __name__ == '__main__':
    main()
