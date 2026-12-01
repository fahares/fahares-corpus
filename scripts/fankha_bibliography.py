#!/usr/bin/env python3
"""Fankha's work-level bibliographies, read into citations of named sources (fahares backlog item 42).

Usage:
  fankha_bibliography.py                 count what is read, by source, and the most cited names not in the table
  fankha_bibliography.py --write         also write json/fankha_bibliography.jsonl, one line per bibliography string
  fankha_bibliography.py --sample KEY    print strings read as source KEY (or «-» for those of no known source)

A work's bibliography is a list of strings (fankha_parser.split_bib_citations splits Fankha's block on «؛» and joins a
bare number to the citation before it). One string may still hold several citations, «بریگل 1292، فهرستواره منزوی
168/1», and prose around them, «سرکیس 1291/2 که هیچیک از این کار او نام نبرده‌اند». Each string is read here into

  {source, name, volume, page, page_end, note}

per citation: `source` is the key of catalogs/bibliography_sources.tsv (null for a name not in the table), `name` the
words Fankha wrote for it, `volume` and `page` the place («243/6» is page 243 of volume 6, Fankha's order; «6: 243»
and «ج 6 ص 243» volume first), and `note` the words of the string that are neither a name nor a place.

The names of the sources are in catalogs/bibliography_names.tsv, the table of equivalents: الذریعة, الذریعه and ذریعه
are one source, کشف الظنون, حاجی خلیفه and چلبی another. A name counts where a citation can begin: at the start of the
string or after «،»، «؛»، «-» or «و», and followed by a place, a separator or the end. So «ریو» in «بریو» or «دنا» in
a sentence is not read as a source.

The site reads the same strings with its own patterns (App\\Support\\BibliographyLinks), and takes the new names of the
table into source_citation_forms with `php artisan sources:import-bibliography-names`.
"""
import argparse
import collections
import csv
import glob
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / 'catalogs' / 'bibliography_sources.tsv'
NAMES = ROOT / 'catalogs' / 'bibliography_names.tsv'
# the parsed volumes live in the main checkout (json/ is not in git)
JSON_DIRS = [ROOT / 'json' / 'fankha', Path('/home/tabib/projects/apps/fahares-corpus/json/fankha')]
OUT = 'fankha_bibliography.jsonl'

DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')
HARAKAT = re.compile('[ً-ْـ]')


def normalize(s: str) -> str:
    """One character for one: the spellings a name is matched in (as the site's BibliographyLinks::normalize)."""
    return s.translate(str.maketrans({'ي': 'ی', 'ى': 'ی', 'ك': 'ک', 'ة': 'ه', 'ۀ': 'ه', 'أ': 'ا', 'إ': 'ا', 'آ': 'ا',
                                      'ؤ': 'و', '‌': ' '})).translate(DIGITS)


def read_tsv(path: Path) -> list:
    with open(path, encoding='utf-8') as f:
        lines = [l for l in f if not l.startswith('#')]
    return list(csv.DictReader(lines, delimiter='\t', quoting=csv.QUOTE_NONE))


def load_names():
    keys = {r['key'] for r in read_tsv(SOURCES)}
    names = []
    for r in read_tsv(NAMES):
        if r['key'] not in keys:
            raise SystemExit(f"{NAMES.name}: {r['key']} is not in {SOURCES.name}")
        names.append((r['key'], r['name']))
    # longest first, so «بروکلمان ذیل» wins over «بروکلمان» and «فهرست مشترک پاکستان» over «فهرست مشترک»
    names.sort(key=lambda kn: -len(kn[1]))
    alts = []
    for key, name in names:
        words = [re.escape(w) for w in re.split(r'[\s،,]+', normalize(HARAKAT.sub('', name))) if w]
        alts.append((key, r'\s*[،,]?\s*'.join(words)))
    # where a citation may begin, and what may follow its name
    before = r'(?:(?<=^)|(?<=[\s،,؛;\-–(«]))'
    after = r'(?=\s*(?:[:،,(\-–]|ج\s*\d|ص\s*\d|صص|قرن|\d|$|؛|و\s|\.|«))'
    pattern = re.compile(before + '(?:' + '|'.join(f'(?P<k{i}>{alt})' for i, (_, alt) in enumerate(alts)) + ')' + after)
    volumes = {r['key']: int(r['volumes']) for r in read_tsv(SOURCES) if r['volumes']}
    return pattern, [k for k, _ in alts], volumes


PLACE = re.compile(
    r'ج\s*(?P<jv>\d+)\s*[،,:]?\s*(?:صص|ص|ستون)\s*(?P<jp>\d+)(?:\s*[-–]\s*(?P<jpe>\d+))?'
    r'|(?P<a>\d+)(?:\s*[-–]\s*(?P<ae>\d+))?\s*/\s*(?P<b>\d+)(?:\s*[-–]\s*(?P<be>\d+))?'
    r'|(?P<cv>\d+)\s*:\s*(?P<cp>\d+)(?:\s*[-–]\s*(?P<cpe>\d+))?'
    r'|(?:صص|ص)\s*(?P<sp>\d+)(?:\s*[-–]\s*(?P<spe>\d+))?'
    r'|(?P<n>\d+)(?:\s*[-–]\s*(?P<ne>\d+))?'
)


def places(tail: str, raw: str):
    """The places in the text after a name (normalized), and the text without them (the note, as written in raw)."""
    out = []
    note = []
    cursor = 0
    volume = None
    for m in PLACE.finditer(tail):
        gap = tail[cursor:m.start()]
        # «(10 نسخه)», «ش 129», «قرن 12», «سال 4»: a number that is not a place
        if re.search(r'(?:ش|شماره|رقم|قرن|سال|چاپ|چ|ط|دفتر|مجلد)\s*\.?\s*$', gap) or re.match(r'\s*(?:نسخه|ق\b|ش\b|هـ|م\b)', tail[m.end():]):
            continue
        g = {k: (int(v) if v else None) for k, v in m.groupdict().items()}
        if g['jv'] is not None:
            place = (g['jv'], g['jp'], g['jpe'])
        elif g['b'] is not None:
            place = (g['b'], g['a'], g['ae'])
        elif g['cv'] is not None:
            place = (g['cv'], g['cp'], g['cpe'])
        elif g['sp'] is not None:
            place = (volume if re.fullmatch(r'\s*و\s*', gap) else None, g['sp'], g['spe'])
        else:
            # «130/24 و 131»: a bare page joined by «و» is in the volume before it
            place = (volume if out and re.fullmatch(r'\s*[و،,]\s*', gap) else None, g['n'], g['ne'])
        volume = place[0]
        out.append({'volume': place[0], 'page': place[1], 'page_end': place[2]})
        note.append(raw[cursor:m.start()])
        cursor = m.end()
    note.append(raw[cursor:])
    text = re.sub(r'\s+', ' ', ' '.join(note))
    text = re.sub(r'(?:^|(?<=\s))(?:و|ج|ص|صص|ستون)(?=\s|$)', ' ', text)
    text = re.sub(r'^[\s:،,؛;.\-–]+|[\s:،,؛;.\-–]+$', '', re.sub(r'\s+', ' ', text))
    return out, text or None


def fit(place: dict, volumes) -> dict:
    """The place as the source's volumes allow: a one-volume book's page is in volume 1, and «1/55» (volume first,
    against Fankha's order) is read the other way round when only that order names a volume the book has. Pages
    counted on across volumes («کشف الظنون 1266») keep no volume here: the site finds it from the pages each volume
    holds."""
    v, p = place['volume'], place['page']
    if not volumes or p is None:
        return place
    if v is None and volumes == 1:
        return {**place, 'volume': 1}
    if v is not None and v > volumes and 1 <= p <= volumes:
        return {**place, 'volume': p, 'page': v, 'page_end': None}
    return place


def read(text: str, pattern, keys, volumes=None):
    """The citations of one bibliography string."""
    plain = HARAKAT.sub('', text)
    norm = normalize(plain)
    hits = []
    for m in pattern.finditer(norm):
        key = keys[int(next(g for g, v in m.groupdict().items() if v is not None)[1:])]
        hits.append((m.start(), m.end(), key))
    # the string begins with the name of a source not in the table, «اثر آفرینان 349/4»: a few words and a place
    # before the first known name (or with none); words with no place before it are a note to it
    first = re.match(r'[^\d]*', norm).end()
    if (not hits or first < hits[0][0]) and first < len(norm) and len(norm[:first].split()) <= 8:
        hits.insert(0, (0, first, None))
    elif not hits:
        hits.insert(0, (0, len(norm), None))
    cites = []
    for i, (start, end, key) in enumerate(hits):
        stop = hits[i + 1][0] if i + 1 < len(hits) else len(norm)
        found, note = places(norm[end:stop], plain[end:stop])
        name = re.sub(r'^[\s:،,؛;\-–(«]+|[\s:،,؛;\-–(]+$', '', plain[start:end])
        if key is None:  # «دار صدام ص 83»: the name of an unknown source, without the «ج» or «ص» of its place
            name = re.sub(r'(?:[\s،,]+(?:ج|ص|صص|ش|جلد))+$', '', name)
        if i == 0 and start > 0:
            prefix = re.sub(r'^[\s:،,؛;.\-–]+|[\s:،,؛;.\-–]+$', '', plain[:start])
            note = ' '.join(filter(None, [prefix, note])) or None
        for p in found or [{'volume': None, 'page': None, 'page_end': None}]:
            cites.append({'source': key, 'name': name or None, **fit(p, (volumes or {}).get(key)), 'note': note})
            note = None  # the note once, with the first place
    return cites


def strings():
    folder = next((d for d in JSON_DIRS if d.is_dir()), None)
    if not folder:
        raise SystemExit('no json/fankha volumes: run the parser first')
    for path in sorted(glob.glob(str(folder / 'fankha_vol_*.json'))):
        vol = json.load(open(path, encoding='utf-8'))
        for w_index, work in enumerate(vol['works']):
            for b_index, text in enumerate(work.get('bibliography') or []):
                yield {'fankha_volume': vol['volume_number'], 'work_index': w_index, 'title': work.get('primary_title'),
                       'index': b_index, 'text': text}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--sample', metavar='KEY')
    args = ap.parse_args()
    pattern, keys, volumes = load_names()

    by_source = collections.Counter()
    strings_with = collections.Counter()
    unknown = collections.Counter()
    total = cites_n = placed = 0
    out = open(next(d for d in JSON_DIRS if d.is_dir()).parent / OUT, 'w', encoding='utf-8') if args.write else None
    for row in strings():
        total += 1
        cites = read(row['text'], pattern, keys, volumes)
        row['citations'] = cites
        if out:
            out.write(json.dumps(row, ensure_ascii=False) + '\n')
        if any(c['source'] for c in cites):
            strings_with['known'] += 1
        for c in cites:
            cites_n += 1
            by_source[c['source'] or '-'] += 1
            placed += c['page'] is not None
            if not c['source'] and c['name']:
                unknown[re.sub(r'\s+', ' ', normalize(c['name']))] += 1
        if args.sample and any((c['source'] or '-') == args.sample for c in cites):
            print(row['text'], '=>', json.dumps([{k: v for k, v in c.items() if v is not None} for c in cites], ensure_ascii=False))
    if args.sample:
        return
    print(f'{total} strings, {cites_n} citations ({placed} with a page); '
          f"{strings_with['known']} strings ({strings_with['known'] * 100 / total:.1f}%) name a source of the table")
    for key, n in by_source.most_common():
        print(f'  {n:6d}  {key}')
    print('names not in the table, most cited:')
    for name, n in unknown.most_common(40):
        print(f'  {n:6d}  {name}')
    if out:
        out.close()
        print(f'wrote {out.name}')


if __name__ == '__main__':
    main()
