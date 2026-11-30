#!/usr/bin/env python3
"""The copies Fankha lists under a «غیر همانند» entry, for the site's `fahares:mark-distinct-copies` (fahares backlog
item 12, step 14.479), which sets metadata.is_distinct_work on them.

Only a plain «غیر همانند» entry counts (is_distinct in fankha_v2_rebuild_export): a hedged one («ظاهراً …»، «بعضاً …»)
does not say it of each copy, and its copies are only counted.

Each v2 copy is found on the site among the copies of Fankha's catalogue (their Fankha entry, read from --db, the
production copy fahares_prod, whose ids are production's):
  1. by its text (normalised as the comparison does), when one site copy and one v2 copy hold it;
  2. else by volume, city, library and shelfmark, when one site copy of that volume has them and its page is within
     one of the v2 copy's;
  3. else by volume and shelfmark alone on that page or the next (a library the site names otherwise), when one
     site copy has them.
The file gives each copy its id with its stable key, the Fankha volume and the shelfmark, which the command checks
before it writes, and the v2 place («v{vol}-{ordinal}#{index}»).

Usage: fankha_v2_distinct_copies_export.py --out FILE [--db fahares_prod] [--left FILE]
"""
import argparse
import glob
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from fankha_v2_db_compare import norm, query, rkey  # noqa: E402
from fankha_v2_rebuild_export import is_distinct  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--db', default='fahares_prod')
    ap.add_argument('--left', help='TSV of the v2 copies not found on the site')
    args = ap.parse_args()

    wanted, counts = [], Counter()
    by_text = defaultdict(int)
    for f in sorted(glob.glob(str(ROOT / 'json/fankha_v2/fankha_vol_*.json'))):
        for w in json.load(open(f, encoding='utf-8'))['works']:
            for i, c in enumerate(w['copies']):
                by_text[rkey(c['raw_text'])] += 1
            h = w.get('heterogeneous')
            if h is None:
                continue
            if not is_distinct(w):
                counts[f"hedged entry ({h['qualifier']}): copies left"] += len(w['copies'])
                continue
            counts['plain entries'] += 1
            for i, c in enumerate(w['copies']):
                wanted.append((w, i, c))

    site_text, site_shelf, site_mark = defaultdict(list), defaultdict(list), defaultdict(list)
    sql = ("select json_object('id', m.id, 'vol', fe.volume_number, 'page', fe.page_start, 'city', m.city, 'library', m.library, "
           "'shelfmark', m.shelfmark, 'raw', fe.copy_text) from manuscripts m join source_entries fe "
           "on fe.legacy_type = 'manuscript' and fe.legacy_id = m.id "
           "where fe.source_id = (select id from catalogs where code = 'fankha')")
    for r in query(args.db, sql):
        site_text[rkey(r['raw'])].append(r)
        site_shelf[(r['vol'], norm(r['city'] or ''), norm(r['library'] or ''), norm(r['shelfmark'] or ''))].append(r)
        site_mark[(r['vol'], norm(r['shelfmark'] or ''))].append(r)

    copies, left, used = [], [], set()
    for w, i, c in wanted:
        vol = w['key']['vol']
        place = f"v{vol}-{w['key']['ordinal']}#{i}"
        k = rkey(c['raw_text'])
        hit, how = None, None
        if by_text[k] == 1 and len(site_text.get(k, [])) == 1:
            hit, how = site_text[k][0], 'text'
        else:
            page = (c.get('provenance') or {}).get('page_start') or 0
            near = [r for r in site_shelf.get((vol, norm(c['city'] or ''), norm(c['library'] or ''), norm(c['shelfmark'] or '')), [])
                    if abs((r['page'] or 0) - page) <= 1]
            if len(near) == 1:
                hit, how = near[0], 'shelfmark'
            elif c['shelfmark']:
                near = [r for r in site_mark.get((vol, norm(c['shelfmark'])), []) if abs((r['page'] or 0) - page) <= 1]
                if len(near) == 1:
                    hit, how = near[0], 'shelfmark without the library'
        if not hit or hit['id'] in used:
            counts['copies not found on the site' if not hit else 'copies found twice, left'] += 1
            left.append((place, c['city'] or '', c['library'] or '', c['shelfmark'] or '', c['raw_text'].split('\n')[0][:120]))
            continue
        used.add(hit['id'])
        counts[f'copies found by {how}'] += 1
        copies.append({'id': hit['id'], 'volume': hit['vol'], 'shelfmark': hit['shelfmark'], 'v2': place})

    copies.sort(key=lambda r: r['id'])
    out = {'source': f'copies under a plain «غیر همانند» entry of fankha parser v2, matched on {args.db}, {date.today()}',
           'copies': copies}
    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=0)
        fh.write('\n')
    if args.left:
        with open(args.left, 'w', encoding='utf-8') as fh:
            fh.write('v2\tcity\tlibrary\tshelfmark\thead\n')
            for row in left:
                fh.write('\t'.join(s.replace('\t', ' ').replace('\n', ' ') for s in row) + '\n')
    print(len(copies), 'copies')
    for k, n in sorted(counts.items()):
        print(f'  {k}: {n}')


if __name__ == '__main__':
    main()
