"""The cataloger's Persian text of Fankha in Persian letters: Arabic «ي» and «ك» become «ی» and «ک» (fahares step 14.496,
backlog item 124).

The print was set with both forms and its page image does not tell them apart in the middle of a word, so this is a
spelling rule, not a reading. Left as they are: the heading lines (●, which titles and subjects are read from), the
incipit and explicit lines (the manuscript's own words), whatever stands inside «…» (quotations), and every stretch of
a line that has no Persian in it. A line is cut at «؛», «:» and «. »; a stretch is Persian when it has a letter only
Persian has (پ چ ژ گ), a ZWNJ, or a word only Persian uses (که، این، است، را، از، می، نیز، …), or when it is the value
of one of the cataloger's labels («کا:»، «تا:»، «جا:»، «خط:»، «مهر:»، …). A line takes the rule
only when one of its words could only be Persian and is written with «ي» or «ك» (the lines step 14.487 measured).
Final «ى» stays.

    python3 -I yk_persian.py <corpus> [--write] [--report out.tsv]
"""
import glob
import re
import sys

corpus = sys.argv[1]
write = '--write' in sys.argv
report = sys.argv[sys.argv.index('--report') + 1] if '--report' in sys.argv else None
# the changed stretches with their volume and pages, for the site's fields (fahares reviews:yk-patches)
changes = sys.argv[sys.argv.index('--changes') + 1] if '--changes' in sys.argv else None
PAGE = re.compile(r'<!--\s*page:\s*(\d+)\s*-->')

AR = str.maketrans({'ي': 'ی', 'ك': 'ک'})
SIGNAL = {'كه', 'اين', 'يك', 'ميشود', 'كرده', 'كرد', 'نيز', 'بيشتر', 'كتابي', 'اينكه', 'آنكه', 'ايشان', 'يكي', 'ديگر',
          'همين', 'چنين', 'كند', 'كنند', 'ميكند', 'ميباشد'}
PERSIAN_WORDS = {'که', 'این', 'است', 'را', 'از', 'می', 'نیز', 'شده', 'کرده', 'کرد', 'کند', 'کنند', 'ها', 'های', 'یک',
                 'یکی', 'دیگر', 'همین', 'چنین', 'بود', 'باشد', 'گفته', 'نوشته', 'آمده', 'شود', 'دارد', 'دارای', 'اینکه',
                 'آنکه', 'ایشان', 'وی', 'بیشتر', 'برخی', 'هر', 'سپس', 'پس', 'اند', 'نیست', 'هست', 'مؤلف', 'کتابی'}
LABEL = re.compile(r'(?:^|[\s،؛])(?:کا|تا|جا|خط|مهر|تملک|جلد|کاغذ|اندازه|افتادگی|واقف|وقف|کاتب|تاریخ)\s*$')
AMBIGUOUS = {'این', 'هر', 'وی', 'پس'}
WORD = re.compile(r'[\w‌]+')


def persian_line(line):
    return any(('ي' in w or 'ك' in w) and (re.search('[پچژگ]', w) or w in SIGNAL) for w in WORD.findall(line))


def persian_stretch(s):
    if re.search('[پچژگ‌]', s):
        return True
    found = [w.translate(AR) for w in WORD.findall(s) if w.translate(AR) in PERSIAN_WORDS]
    # «این», «هر», «وی» and «پس» are Arabic words too («أين»، «هرّ»): alone they do not make a stretch Persian
    return len(found) > 1 or any(w not in AMBIGUOUS for w in found)


def convert(line, stretches=None):
    out = []
    # quotations stay; the rest is cut into stretches
    for i, part in enumerate(re.split(r'(«[^»]*»)', line)):
        if i % 2:
            out.append(part)
            continue
        pieces = re.split(r'((?:؛|:|\.\s))', part)
        for j, piece in enumerate(pieces):
            # the value of a cataloger's label («کا: …», «جا: …») is his own text, a scribe's name too
            label = j >= 2 and pieces[j - 1] == ':' and LABEL.search(pieces[j - 2].translate(AR))
            new = piece.translate(AR) if label or persian_stretch(piece) else piece
            if new != piece and stretches is not None:
                stretches.append([piece.strip(), new.strip()])
            out.append(new)
    return ''.join(out)


rows = []
found = []
for f in sorted(glob.glob(corpus + '/text/fankha/fankha_vol_*.txt')):
    vol = int(f[-6:-4])
    lines = open(f).read().split('\n')
    changed = 0
    page = None
    for i, line in enumerate(lines):
        marks = [int(m) for m in PAGE.findall(line)]
        first = page
        page = marks[-1] if marks else page
        s = line.strip()
        if s.startswith(('●', 'آغاز', 'انجام')) or not persian_line(line):
            continue
        stretches = []
        new = convert(line, stretches)
        if new != line:
            found.append({'vol': vol, 'line': i + 1, 'pages': sorted({p for p in [first, *marks] if p}), 'stretches': stretches})
            old_words = WORD.findall(line)
            new_words = WORD.findall(new)
            pairs = [(a, b) for a, b in zip(old_words, new_words) if a != b]
            rows.append((vol, i + 1, len(pairs), line, new))
            lines[i] = new
            changed += 1
    if write and changed:
        open(f, 'w').write('\n'.join(lines))

if changes:
    import json
    json.dump(found, open(changes, 'w'), ensure_ascii=False)
print('lines', len(rows), 'words', sum(r[2] for r in rows))
if report:
    with open(report, 'w') as o:
        o.write('vol\tline\twords\told\tnew\n')
        for r in rows:
            o.write('\t'.join(map(str, r)) + '\n')
