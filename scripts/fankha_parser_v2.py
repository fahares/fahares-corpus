#!/usr/bin/env python3
"""
Fankha parser v2 (fahares item 87).

Line-classifying rewrite of fankha_parser.py. It reuses v1's title/subject/language and author-date helpers
(they score 100% on the gold set) and replaces everything that decides which piece of text belongs to which
field. Design and JSON shape: fahares/docs/plans/fankha-parser-v2.md, sections 4 and 8.

Main differences from v1:
- page tags are removed from every line before parsing; each line keeps its line number and pages;
- an incipit/explicit ends at the end of its line (or where a physical-description group starts on it);
- text before the first physical label of the physical line is a leading segment, split into contents scope,
  copy description («غیر همانند»), original-copy reference and notes;
- the physical line is tokenised into «؛» groups and «،» chunks, each chunk read by its leading label;
- hedge words are split off structural values into `hedge`;
- an author line is recognised by the Latin line that follows it, with or without dates.

Usage: fankha_parser_v2.py [VOL ...]   (default: all 34 volumes; writes json/fankha_v2/)
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from certainty import add_levels  # noqa: E402
from fankha_parser import (  # noqa: E402
    parse_header_line, extract_title_form_and_clean, parse_subjects, parse_languages, parse_date_triad,
    extract_author_and_date, is_author_line, is_bib_citation, split_bib_citations, is_catalog_citation,
)

PARSER_VERSION = '2.11.0'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = re.compile(r'<!--\s*page:\s*(\d+)\s*-->')
INVISIBLE = re.compile(r'[‎‏‪-‮﻿]')
LATIN = re.compile(r'[A-Za-zāīūḥṣṭẓḍčšžġḡ‘’]')
PERSIAN = re.compile(r'[؀-ۿ]')

# ---------------------------------------------------------------- text preparation

class Line:
    __slots__ = ('no', 'text', 'page_start', 'page_end', 'tag_at')

    def __init__(self, no, text, page_start, page_end, tag_at):
        self.no, self.text, self.page_start, self.page_end, self.tag_at = no, text, page_start, page_end, tag_at


def prepare(text: str) -> List[Line]:
    """Strip page tags. `tag_at` is the offset in the cleaned text where the last mid-line tag stood."""
    out, page = [], 1
    for i, raw in enumerate(text.split('\n'), 1):
        start = page
        tag_at = None
        pieces, pos = [], 0
        for m in PAGE.finditer(raw):
            pieces.append(raw[pos:m.start()])
            before = ' '.join(''.join(pieces).split())
            if before and raw[m.end():].strip():
                tag_at = len(before)
            page = int(m.group(1))
            pos = m.end()
        pieces.append(raw[pos:])
        clean = re.sub(r'\s+', ' ', INVISIBLE.sub('', ''.join(pieces))).strip()
        if start != page and not ''.join(pieces[:1]).strip():
            start = page          # tag at the start of the line: the line belongs to the new page
        out.append(Line(i, clean, start, page, tag_at))
    return out

# ---------------------------------------------------------------- hedges

# a hedge word stands before a space, or glued to a date (fahares step 14.773: «محتملاًقرن12», «احتمالا1050»)
HEDGE_LEAD = re.compile(r'^(?P<h>[؟?]|منسوب\s+به|گویا|ظاهراً|ظاهرا|احتمالاً|احتمالا|محتملاً|محتملا|شاید|به\s+احتمال\s+قوی)'
                        r'(?:\s+از)?(?:\s+|$|(?=[0-9۰-۹٠-٩]|قرن|سده))')
HEDGE_TAIL = re.compile(r'\s*(?P<h>\((?:؟|\?|احتمالاً|احتمالا|ظاهراً|ظاهرا|گویا)\)|[؟?])$')


def split_hedge(v: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    if not v:
        return v, None
    hedges = []
    m = HEDGE_LEAD.match(v)
    if m:
        hedges.append(m.group('h'))
        v = v[m.end():]
    m = HEDGE_TAIL.search(v)
    if m:
        hedges.append(m.group('h').strip('()'))
        v = v[:m.start()]
    v = v.strip(' ،؛.:')
    return (v or None), (' '.join(hedges) or None)


def split_name_hedge(v: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """split_hedge for a person's name, where a final «؟» or «(؟)» is a doubt about reading its last word, not about
    the person (fahares step 14.766): it stays in the name. «(گویا)» after a name, and a hedge word before it, are hedges."""
    m = HEDGE_TAIL.search(v or '')
    if m and m.group('h').strip('()') in ('؟', '?'):
        name, hedge = split_hedge(v[:m.start()])
        mark = m.group('h')
        return ((name + (' ' if mark.startswith('(') else '') + mark) if name else None), hedge
    return split_hedge(v)

# ---------------------------------------------------------------- scripts (rulings of question 2)

SCRIPT_TYPES = ['شکسته نستعلیق', 'نستعلیق شکسته', 'نستعلیق', 'نسخ', 'شکسته', 'تعلیق', 'رقاع', 'رقعه', 'رقعی', 'ثلث',
                'کوفی', 'ریحان', 'محقق', 'توقیع', 'غبار', 'دیوانی', 'سیاق', 'مغربی', 'بهار', 'تحریری', 'تایپی',
                'لاتین', 'پهلوی', 'ارمنی', 'عبری', 'سریانی', 'گرجی', 'اویغوری', 'دیونا گری', 'دیوناگری', 'اوستایی',
                'مسند', 'عربی', 'ترکی', 'سنسکریت', 'چاپی', 'سنگی']
SCRIPT_TYPE_RE = re.compile('|'.join(sorted(map(re.escape, SCRIPT_TYPES), key=len, reverse=True)))


def parse_script_item(item: str) -> Dict[str, Any]:
    item = ' '.join(item.split())
    quals = []
    m = re.search(r'مایل\s+به\s+\S+', item)          # «نسخ مایل به رقعه»: one script, qualified
    if m:
        quals.append(m.group(0))
        item = (item[:m.start()] + item[m.end():]).strip()
    types = SCRIPT_TYPE_RE.findall(item)
    if 'شکسته نستعلیق' in types or 'نستعلیق شکسته' in types:
        types = [t for t in types if t not in ('شکسته', 'نستعلیق', 'نستعلیق شکسته')]
        types = ['شکسته نستعلیق'] + [t for t in types if t != 'شکسته نستعلیق']
    base = [t for t in types if t != 'تحریری'] or types
    typ = base[0] if base else None
    rest = SCRIPT_TYPE_RE.sub(' ', item)
    if 'تحریری' in types and typ != 'تحریری':
        quals.append('تحریری')
    quals += [w for w in re.split(r'\s+و\s+|\s+', rest.strip()) if w and w != 'و']
    return {'type': typ, 'qualifiers': quals}


def parse_scripts(raw: Optional[str]) -> List[Dict[str, Any]]:
    """«نسخ و نستعلیق تحریری» → two scripts; «نستعلیق راسته و چلیپا» → one script with two qualifiers."""
    if not raw:
        return []
    items: List[Dict[str, Any]] = []
    for part in re.split(r'\s*،\s*', raw):
        words = re.split(r'\s+و\s+', part)
        for w in words:
            w = w.strip()
            if not w:
                continue
            it = parse_script_item(w)
            if it['type'] is None and items:          # «… راسته و چلیپا»: qualifiers of the previous script
                items[-1]['qualifiers'] += it['qualifiers']
            else:
                items.append(it)
    return items

# ---------------------------------------------------------------- shared splitting helpers

def unclosed(s: str) -> set:
    """Positions of the (, [ and « that never close: a catalogue that forgot a » («العبد المذنب محمد 1230 (بیضی)…)
    would otherwise hide every field after it (folios, lines, size) inside the quotation."""
    stack = []
    for i, ch in enumerate(s):
        if ch in '([«':
            stack.append(i)
        elif ch in ')]»' and stack:
            stack.pop()
    return set(stack)


# a line count written after the leaves or the binding with no «،» between («2گ (142پ-143پ) 17 سطر (9×14)»)
LINES_GLUED = re.compile(r'^(?P<head>(?:\d[\d/]*\s*(?:گ|برگ|ص)|جلد\s*:?)\S*.*?)\s+'
                         r'(?P<tail>\d+(?:\s*(?:[-–+]|و|تا|یا)\s*\d+)*\s*سطر(?!ها).*)$')


def lines_apart(chunks: List[str]) -> List[str]:
    """The chunks, with a line count glued to the leaves or the binding before it as a chunk of its own."""
    out = []
    for ch in chunks:
        m = LINES_GLUED.match(ch)
        if m and '(' not in m.group('tail')[:m.group('tail').find('سطر')]:
            # «جلد: 25 سطر»: no binding was written, only the count
            out += ([] if re.match(r'^جلد\s*:?$', m.group('head').strip()) else [m.group('head').strip()]) + [m.group('tail').strip()]
        else:
            out.append(ch)
    return out


def split_outside(s: str, sep: str) -> List[str]:
    """Split on sep outside (), [] and «» (an opening mark that never closes protects nothing)."""
    out, depth, cur = [], 0, []
    skip = unclosed(s)
    for i, ch in enumerate(s):
        if ch in '([«' and i not in skip:
            depth += 1
        elif ch in ')]»' and depth:
            depth -= 1
        if ch == sep and depth == 0:
            out.append(''.join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append(''.join(cur))
    return [x.strip() for x in out]


TRAILING_CITATION = re.compile(r'(\[[^\[\]]*\](?:\s*و\s*\[[^\[\]]*\])*)\s*$')


def take_trailing_citation(s: str) -> Tuple[str, Optional[str]]:
    m = TRAILING_CITATION.search(s)
    if not m:
        return s, None
    inner = re.findall(r'\[([^\[\]]*)\]', m.group(1))
    if not inner or not all(is_bib_citation(x.strip()) or is_catalog_citation(x.strip()) for x in inner):
        return s, None
    return s[:m.start()].rstrip(' ؛،'), m.group(1).strip()

# ---------------------------------------------------------------- work header

LABEL_LINE = re.compile(r'^(?P<l>وابسته به|تاریخ تألیف|تاریخ تالیف|سال تألیف|سال تالیف|زمان تألیف|زمان تالیف|تاریخ ترجمه|تألیف|تاریخ اجازه|اجازه|'
                        r'اهداء به|اهدا به|اهداءبه|اهدایی به|اهداء|اهدا|به درخواست|به دستور|به امر|به فرمایش|به خواهش|به نام|'
                        r'چاپ|آغاز(?: کتاب| متن)?|انجام(?: کتاب| متن)?|شرح و حواشی|شروح و حواشی|مترجم|اسم مترجم|اصل از)\s*:\s*(?P<v>.*)$')
DATE_LABELS = ('تاریخ تألیف', 'تاریخ تالیف', 'سال تألیف', 'سال تالیف', 'زمان تألیف', 'زمان تالیف', 'تاریخ ترجمه', 'تألیف',
               'تاریخ اجازه', 'اجازه')
PATRON_LABELS = ('اهداء به', 'اهدا به', 'اهداءبه', 'اهدایی به', 'اهداء', 'اهدا', 'به درخواست', 'به دستور', 'به امر',
                 'به فرمایش', 'به خواهش', 'به نام')
# the date label printed with no colon, as the entry's first line: «تاریخ تألیف 1103ق», «تألیف میان 1240 تا 1250.»
# (fahares backlog item 145: v1's author test took the line for an author who died in that year)
# not a sentence that opens with the same words («تاریخ تألیف کتاب پس از سال 1077 بوده است.»)
BARE_DATE_LINE = re.compile(r'^(?:(?:تاریخ|سال|زمان)\s+(?:تألیف|تالیف|ترجمه)\s+(?P<v>(?=[^\d]{0,25}\d)(?!.*(?:است|بوده|کتاب|رساله|این)).{1,70})'
                            r'|تألیف\s+(?P<m>میان\s+\d.{1,30}))$')
# a line with no transliteration under it that reads as a sentence about the work, not as a name: it has a word
# no name has («در», «که», «مورخ» …) or opens a citation («[الذریعه …»). «معروف به», «ملقب به» belong to names
# (fahares backlog item 145)
SENTENCE_WORD = re.compile(r'(?:^|\s)(?:در|که|با|تا|بر|را|است|مورخ|سال|سال‌های|سالهای|تاریخ|مطابق|میان|جهت|طبق|سواد|نقل|ذکر|از|'
                           r'(?<!معروف )(?<!ملقب )(?<!مشهور )(?<!متخلص )(?<!منسوب )به)(?=\s|$)')
AUTHOR_HEDGE_HEAD = re.compile(r'^(?:[؟?\s:]|منسوب به|شاید از|ظاهراً از|ظاهرا از|ظاهراً|ظاهرا|احتمالاً از|احتمالا از|احتمالاً|احتمالا|'
                               r'محتملا از|محتملاً از|گویا از|گویا|از)+')


def is_sentence_line(line: str) -> bool:
    if line.startswith('['):
        return True
    name, _ = extract_author_and_date(line)
    return bool(SENTENCE_WORD.search(AUTHOR_HEDGE_HEAD.sub('', name or '').strip()))
# a work's numbered incipit or explicit, which copies cite as «برابر2»: on a line of its own («آغاز 2: …»,
# «آغاز1: …»), or as the value of the label («آغاز: 1: دیباچه: …», «آغاز کتاب: آغاز 1: …»)
NUM_IE_LINE = re.compile(r'^(?P<side>آغاز|انجام)(?:\s+(?:کتاب|متن))?\s*\(?(?P<n>\d{1,2})\)?\s*:\s*(?P<v>\S.*)$')
# «1: …», «1. …», «(1): …», «آغاز 1: …»; a dot only right after the number («1. بسمک»), not in «1.5»
NUM_IE_VALUE = re.compile(r'^(?:(?P<side>آغاز|انجام)\s*)?\(?(?P<n>\d{1,2})\)?\s*(?::|\.(?!\d))\s*(?P<v>\S.*)$')
# the next number on the same line: «1: بسمله … 2: بسمله …»
NUM_IE_NEXT = re.compile(r'\s+(?=\(?\d{1,2}\)?\s*:\s)')
# a short name before the text of a numbered incipit: «دیباچه: …», «متن: …»
NUM_IE_LABEL = re.compile(r'^(?P<l>[^\d:؛«»()]{2,20}?)\s*:\s*(?P<v>\S.*)$')


SIDE = {'incipit': 'آغاز', 'explicit': 'انجام'}


def numbered_ies(n, v):
    """One numbered incipit, or several when the line runs on into the next numbers in order («1: … 2: …»)."""
    out = [numbered_ie(n, v)]
    pieces = NUM_IE_NEXT.split(v)
    if len(pieces) > 1:
        items, want = [], int(n)
        for i, p in enumerate(pieces):
            m = NUM_IE_VALUE.match(p) if i else None
            if i and m and int(m.group('n')) == want + 1:
                want += 1
                items.append((want, m.group('v')))
            elif items:
                items[-1] = (items[-1][0], items[-1][1] + ' ' + p)
            else:
                items.append((int(n), p))
        if len(items) > 1:
            out = [numbered_ie(k, t) for k, t in items]
    return out


def numbered_ie(n, v):
    lm = NUM_IE_LABEL.match(v)
    if lm and len(lm.group('l').split()) <= 2:
        return {'n': int(n), 'label': lm.group('l').strip(), 'text': lm.group('v').strip()}
    return {'n': int(n), 'label': None, 'text': v.strip()}


# a part of a work named before its incipit or explicit: «جلد دوم: …», «دفتر 3: …»
PART_LINE = re.compile(r'^(?P<l>(?:جلد|ج|مجلد|دفتر|قسمت|بخش|ربع|مقاله|کتاب|فن|جزء|جزو)\s*[^:؛«»]{0,15}?)\s*:\s*(?P<v>\S.*)$')
HETERO_LINE = re.compile(r'^(?P<q>ظاهراً|ظاهرا|بعضاً|بعضا|احتمالاً|احتمالا|گویا)?\s*غیر\s?همانند\s*:?\s*$')
HETERO_QUAL = {'بعضاً': 'partial', 'بعضا': 'partial'}
# «علی بن ابی طالب (ع)، امام اول», «…، پیامبر اسلام», «…، خلیفه عباسی»; not a name after the comma such as
# «اموی، امام الدین یوسف» or «امام ویردی بیگ» (fahares step 14.141)
_ORD = r'(?:اول|دوم|سوم|چهارم|پنجم|ششم|هفتم|هشتم|نهم|دهم|یازدهم|دوازدهم)'
EPITHET_TAIL = re.compile(r'،\s*(?P<e>امام\s+' + _ORD + r'|پیامبر\s+\S+(?:\s+\S+)?|خلیفه\s+(?:اموی|عباسی|فاطمی|عثمانی|' + _ORD[3:-1] + r'))$')


PERSIAN_LETTER = re.compile('[\u0621-\u064A\u067E\u0686\u0698\u06A9\u06AF\u06CC]')
# a transliteration line that ends in a Persian name: OCR joined the author's line to it (fahares step 14.146)
GLUED_AUTHOR = re.compile(r'^(?P<l>[^\u0600-\u06FF]*[A-Za-zāīū][^\u0600-\u06FF]*?)\s+(?P<p>[\u0600-\u06FF][\u0600-\u06FF\s،]{1,60})$')

# a letter or a joint only the transliteration uses («ā», «š», «‘», «-ol », «-e »)
TRANSLIT_MARK = re.compile(r'[āīūḥṣṭẓḍčšžġḏṯẖ‘’ʻʼ]|\w-(?:ul|ol|il|al|ud|od|e|ye|i|ur|ut)\b')


def is_latin_line(s: str) -> bool:
    return bool(s) and len(LATIN.findall(s)) > len(PERSIAN.findall(s))


# an author line with its transliteration on the same line: «کلن، ویلیام kolen, vīlīyām»
MIXED_AUTHOR = re.compile(r'^(?P<p>[^A-Za-z]*[؀-ۿ][^A-Za-z]*?)\s+(?P<l>[A-Za-zāīūḥṣṭẓḍčšžġḡ‘’][^؀-ۿ]*)$')


def parse_author(line: str, latin: Optional[str]) -> Dict[str, Any]:
    name_raw, date = extract_author_and_date(line)
    name, hedge = split_hedge(name_raw)
    if name and name.startswith('(؟)'):
        name, hedge = name[3:].strip(), (hedge or '؟')
    epithet = None
    if name:
        m = EPITHET_TAIL.search(name)
        if m:
            epithet, name = m.group('e'), name[:m.start()].strip()
    death = None
    if date:
        d_hedge = '؟' if re.search(r'[؟?]', date) else None
        cent, sort_y, _ = parse_date_triad(date)
        death = {'raw': date, 'hedge': d_hedge, 'century': cent, 'sort_year': sort_y}
    translit = latin
    if latin:
        translit = re.sub(r'\s*\([^)]*\)\s*$', '', latin).strip()
    return {'name': name, 'name_raw': name_raw, 'epithet': epithet, 'hedge': hedge,
            'transliteration': translit, 'death': death}


def parse_work_header(lines: List[Line], vol: int, ordinal: int) -> Dict[str, Any]:
    head = lines[0].text.lstrip('●').strip()
    titles, subject_raw, language_raw = parse_header_line(head)
    title, work_form = extract_title_form_and_clean(titles[0] if titles else head)
    languages, src_lang, tgt_lang, lang_unc = parse_languages(language_raw)
    w: Dict[str, Any] = {
        'key': {'vol': vol, 'ordinal': ordinal},
        'provenance': {'page_start': lines[0].page_start, 'page_end': lines[-1].page_end,
                       'line_start': lines[0].no, 'line_end': lines[-1].no},
        'title': title, 'title_line': titles[0] if titles else head, 'work_form': work_form,
        'alt_titles': titles[1:], 'subjects': parse_subjects(subject_raw), 'subject_raw': subject_raw,
        'languages': languages, 'language_raw': language_raw, 'source_language': src_lang,
        'target_language': tgt_lang, 'language_uncertain': lang_unc,
        'transliteration': None, 'alt_transliterations': [], 'original_title': None, 'author': None, 'author_unknown': False, 'translator': None,
        'original_author': None, 'heterogeneous': None, 'identification_uncertain': False,
        'composition': None, 'dedication': None, 'related_work': None, 'print_info': None,
        'description': None, 'incipit': None, 'explicit': None, 'incipit_parts': [], 'explicit_parts': [], 'incipit_numbered': [], 'explicit_numbered': [], 'commentaries': [], 'bibliography': [],
    }
    body = [l for l in lines[1:] if l.text]
    i = 0
    # the author's name glued to the end of the title's transliteration («tohfat-ol molūk لقمان», «loqmān» below it)
    glued = None
    if i < len(body) and (gm := GLUED_AUTHOR.match(body[i].text)) and i + 1 < len(body) \
            and is_latin_line(body[i + 1].text) and not PERSIAN_LETTER.search(body[i + 1].text):
        glued = (gm.group('p').strip(), body[i + 1].text.strip())
        body = body[:i] + [Line(body[i].no, gm.group('l').strip(), body[i].page_start, body[i].page_end, None)] + body[i + 2:]
    if i < len(body) and is_latin_line(body[i].text):
        # a long transliteration runs over several lines (vol 32 «منهاج الدکان»: three lines); an author line is
        # Persian before its Latin line, so every Latin line here is the title's (fahares step 14.141)
        latin = [body[i].text.strip()]
        i += 1
        # only a line with no Persian letter: «… یزدی، محمد بن محمد نصیر yazdī …» is a mixed author line
        while i < len(body) and is_latin_line(body[i].text) and not re.search('[\u0621-\u064A\u067E\u0686\u0698\u06A9\u06AF\u06CC]', body[i].text) \
                and not re.search(r'\(\s*-?\s*\d{1,4}\s*c?\s*(?:-\s*\d{1,4}\s*c?)?\s*\)\s*$', body[i].text):  # an author's, with his dates
            latin.append(body[i].text.strip())
            i += 1
        # a line with no mark of the transliteration is the work's own title in a European language
        # («Le Rythme de La Vie» above «āhang-e hayāt», «Travels in Beloochistan and Sinde») (fahares step 14.146)
        foreign = [l for l in latin if not TRANSLIT_MARK.search(l) and re.search(r'\b[A-Z][a-z]', l)]
        if foreign and len(foreign) < len(latin):
            w['original_title'] = ' '.join(foreign)
            latin = [l for l in latin if l not in foreign]
        parts = [p.strip() for p in ' '.join(latin).split('=') if p.strip()]
        w['transliteration'], w['alt_transliterations'] = (parts[0] if parts else None), parts[1:]
    if glued:
        w['author'] = parse_author(*glued)
    # author: a Persian line followed by a Latin line (dates optional), else v1's author-line test
    elif i < len(body) and not LABEL_LINE.match(body[i].text) and not HETERO_LINE.match(body[i].text):
        cand = body[i].text
        nxt = body[i + 1].text if i + 1 < len(body) else None
        mixed = MIXED_AUTHOR.match(cand)
        if nxt and is_latin_line(nxt) and len(cand) <= 150 and not cand.startswith('['):
            w['author'] = parse_author(cand, nxt)
            i += 2
        elif mixed and len(cand) <= 150:
            w['author'] = parse_author(mixed.group('p').strip(), mixed.group('l').strip())
            i += 1
        elif BARE_DATE_LINE.match(cand):
            pass                     # read as the date of composition below
        elif is_author_line(cand, nxt) and not is_sentence_line(cand):
            w['author'] = parse_author(cand, None)
            i += 1
    desc: List[str] = []
    bib: List[str] = []
    comm_mode = False
    parts_of = None                  # «آغاز: جلد اول: …» and the «جلد دوم: …» lines under it
    num_side = None                  # «آغاز: 1: …» and the «2: …» lines under it
    translated = None                # the «تاریخ ترجمه: …» line the date of composition was read from
    for l in body[i:]:
        t = l.text
        if re.match(r'^(?:مؤلف\s+|پدیدآور\s+)?(?:ناشناخته|ناشناس|نامعلوم)\s*:?$', t):
            w['author_unknown'] = True
            continue
        hm = HETERO_LINE.match(t)
        if hm:
            q = hm.group('q')
            w['heterogeneous'] = {'qualifier': HETERO_QUAL.get(q, 'doubtful') if q else None, 'hedge': q}
            continue
        if re.search(r'همانندی\s+(?:نامعلوم|غیر معلوم|نامشخص)', t) and len(t) < 40:
            w['identification_uncertain'] = True
            continue
        if num_side:
            nm = NUM_IE_VALUE.match(t)
            if nm and (nm.group('side') or SIDE[num_side]) == SIDE[num_side]:
                w[num_side + '_numbered'] += numbered_ies(nm.group('n'), nm.group('v'))
                continue
            num_side = None
        nm = NUM_IE_LINE.match(t)
        if nm:
            num_side = 'incipit' if nm.group('side') == 'آغاز' else 'explicit'
            w[num_side + '_numbered'] += numbered_ies(nm.group('n'), nm.group('v'))
            if w[num_side] is None:
                w[num_side] = t
            continue
        if parts_of:
            pm = PART_LINE.match(t)
            if pm:
                w[parts_of].append({'label': pm.group('l').strip(), 'text': pm.group('v').strip()})
                continue
            parts_of = None
        if comm_mode:
            item = re.sub(r'^\d+[\.\-]\s*', '', t)
            item, _ = take_trailing_citation(item)
            if item:
                w['commentaries'].append(item)
            continue
        if t.startswith('[') and t.endswith(']'):
            inner = t[1:-1].strip()
            if is_bib_citation(inner):
                bib += split_bib_citations(inner)
                continue
        bm = BARE_DATE_LINE.match(t) if not desc and not w['composition'] else None
        if bm:
            t = 'تاریخ تألیف: ' + (bm.group('v') or bm.group('m')).rstrip(' .')
        m = LABEL_LINE.match(t)
        if m:
            lab, v = m.group('l').split()[0] if m.group('l').startswith(('آغاز', 'انجام')) else m.group('l'), m.group('v').strip()
            v, cit = take_trailing_citation(v)
            if cit:
                for x in re.findall(r'\[([^\[\]]*)\]', cit):
                    bib += split_bib_citations(x.strip())
            if lab in ('آغاز', 'انجام'):
                parts = IE_SPLIT.split(v)
                w['incipit' if lab == 'آغاز' else 'explicit'] = parts[0].strip()
                nm = NUM_IE_VALUE.match(parts[0].strip())
                if nm and len(parts) == 1:
                    num_side = 'incipit' if lab == 'آغاز' else 'explicit'
                    w[num_side + '_numbered'] += numbered_ies(nm.group('n'), nm.group('v'))
                pm = PART_LINE.match(parts[0].strip())
                if pm and len(parts) == 1:
                    parts_of = 'incipit_parts' if lab == 'آغاز' else 'explicit_parts'
                    w[parts_of].append({'label': pm.group('l').strip(), 'text': pm.group('v').strip()})
                for part in parts[1:]:
                    pm = IE_START.match(part)
                    if pm and pm.group('l').startswith('انجام') and not w['explicit']:
                        w['explicit'] = part[pm.end():].strip()
            elif lab == 'وابسته به':
                w['related_work'] = v
            elif lab == 'تاریخ ترجمه' and w['composition']:
                desc.append(t)       # the work has its own date of composition; the translation's stays in the text
                continue
            elif lab in DATE_LABELS:
                if translated and lab != 'تاریخ ترجمه':
                    desc.append(translated)
                translated = t if lab == 'تاریخ ترجمه' else None
                pm = re.search(r'[؛،]\s*(?:محل\s*:?\s*تألیف|محل تألیف|محل تالیف|محل صدور|محل نگارش)\s*:?\s*(.+)$', v)
                w['composition'] = {'date': (v[:pm.start()] if pm else v).strip(' ؛،'),
                                    'place': pm.group(1).strip() if pm else None}
            elif lab in PATRON_LABELS:
                w['dedication'] = v
            elif lab == 'چاپ':
                w['print_info'] = v
            elif lab in ('مترجم', 'اسم مترجم'):
                w['translator'] = parse_author(v, None)
            elif lab == 'اصل از':
                w['original_author'] = parse_author(v, None)
            elif lab in ('شرح و حواشی', 'شروح و حواشی'):
                comm_mode = True
                if v:
                    w['commentaries'].append(v)
            continue
        if not desc and not w['author'] and is_latin_line(t):
            continue
        desc.append(t)
    if desc:
        text = '\n'.join(desc)
        text, cit = take_trailing_citation(text)
        if cit:
            for x in re.findall(r'\[([^\[\]]*)\]', cit):
                bib += split_bib_citations(x.strip())
        w['description'] = text or None
    # the entry's sources printed at the end of its last numbered incipit or explicit line
    for side in ('incipit_numbered', 'explicit_numbered'):
        for item in w[side]:
            item['text'], cit = take_trailing_citation(item['text'])
            if cit:
                for x in re.findall(r'\[([^\[\]]*)\]', cit):
                    if is_bib_citation(x.strip()):
                        bib += split_bib_citations(x.strip())
    w['bibliography'] = bib
    return w

# ---------------------------------------------------------------- copies

COPY_HEAD = re.compile(r'^(?:(?P<seq>\d+)\s*[\.\-]\s*)?(?P<loc>.+?)\s*؛\s*شماره\s*نسخه\s*:\s*(?P<shelf>.*)$')
# a heading the OCR bent, tried only on a numbered line: «2. قم،فرهاد معتمد شماره نسخه: …», «4 شیراز علامه
# طباطبائی؛ شماره نسخه 68/3», «6. قم؛ مرکز احیاء؛ برابرشماره نسخه: 4010»; v2 merged such a copy into the one above
# (fahares step 14.146)
COPY_HEAD_LOOSE = re.compile(r'^(?P<seq>\d{1,4})\s*[\.\-]?\s+(?P<loc>[^:\d][^:]{1,80}?)\s*[؛،]?\s*(?:برابر\s*)?شماره\s*نسخه\s*:?\s*(?P<shelf>\S.*)$')


def copy_head(text: str):
    return COPY_HEAD.match(text) or COPY_HEAD_LOOSE.match(text)
IE_START = re.compile(r'^(?P<l>(?:آغاز|انجام)[^:؛]{0,25}?)\s*:\s*')
IE_SPLIT = re.compile(r'\s*؛\s*(?=(?:آغاز|انجام)[^:؛]{0,25}?:)')
# an explicit label after the incipit with no «؛», as printed («آغاز: برابر انجام: …», «برابرانجام:»)
BARE_EXPLICIT = re.compile(r'(?:\s*،?\s+|(?<=برابر)|(?<=برابر\d))(?=انجام(?:\s+(?:نسخه|کتاب|متن))?\s*:)')
PHYS_LABEL = (r'(?:خط\s*:|کا\s*:|بی[‌ ]?کا\b|تا\s*:|بی[‌ ]?تا\b|کاغذ\s*:|جلد\s*:|اندازه\s*:|افتادگی\s*:|'
              r'جا\s*:|\d+\s*گ\b|\d+\s*برگ\b|\d+\s*ص\s*\(|کاتب\s*=)')
# «کاتب: …» opens the copy's own line only at its start; after «نسخه اصل: …؛» it is the original's scribe
PHYS_GROUP_START = re.compile(r'(?:^|؛\s*)(?=' + PHYS_LABEL + r')|^(?=کاتب\s*:)')
# labels printed without their mark (2.4.0): «خط تحریری، بی‌کا، …» and «جلد دوم؛ کاتب: …، تا: …» open the copy's own line
# too, the second only where no original copy was named before it
PHYS_GROUP_LOOSE = re.compile(r'(?:^|؛\s*)(?=خط\s+[^،؛:]{2,25}،\s*(?:بی[‌ ]?کا|کا\s*:|کاتب\s*[:=])|کاتب\s*:\s*[^،؛]{2,60}،\s*(?:تا\s*:|بی[‌ ]?تا)'
                              r'|کا\s*=\s*[^،؛]{2,40}،\s*(?:تا\s*:|بی[‌ ]?تا))')
ORIG_RE = re.compile(r'^(?:نسخه\s+اصل[یی]?|اصل\s+نسخه)\s*:\s*(?P<v>.*)$')
# the label inside a line: after a sentence («… در 627. نسخه اصل: …»), after «؛» in the physical description, or after
# «برابر» of «آغاز و انجام: برابر», or glued to «است» by the OCR («نوشته استنسخه اصل:») (fahares step 14.141); not «متن اصل نسخه:», «آغاز: اصل نسخه:», «پایان نسخه اصل:» or «با نسخه اصل:» (collated with it), which quote or compare the text
ORIG_IN = re.compile(r'(?<!متن )(?<!آغاز )(?<!انجام )(?<!با )(?<!پایان )(?<!موجود )(?<!آغاز: )(?<!انجام: )(?:^|(?<=[\s.؛،])|(?<=است))(?:نسخه\s+اصل[یی]?|اصل\s+نسخه)\s*:\s*(?P<v>[^؛\[\n]+)')
# a second shelfmark on the next line: «شماره نسخه: 272-ف و» / «392-ف نسخه اصل: …»
SHELF_MORE = re.compile(r'^(?P<s>\S+)\s+(?=(?:نسخه\s+اصل|اصل\s+نسخه)\s*:)')
SCOPE_RE = re.compile(r'^(?:جلد|ج\s*\d|مجلد|دفتر|کتاب|باب|فصل|مقاله|مقالت|جزء|جزو|بخش|قسمت|فن|مقصد|مطلب|مجلس|'
                      r'از\s+(?:باب|فصل|کتاب|جلد|ابتدا|آغاز|اول|اواسط|اواخر|برگ|مقاله|جزء|جزو|بخش|\S+\s+تا\s)|تا\s+|شامل\s*:|(?:شامل|دارای|مشتمل\s+بر)\s+(?:ابواب|باب|کتب|کتاب|جلد|مجلد|فصول|بخش|مقالات)|فقط|نیمه|نیمی|حدود\s+(?:یک|دو|سه|نیمی)|مقدمه|خاتمه|دیباچه|'
                      r'تمام|کامل|ناقص|طهارت|صلاة|صلات)'
                      r'|را\s+دارد|را\s+ندارد|آمده\s+است\s*$|کتاب\s+\S+\s+تا|،\s*تا\s+\S')
SCOPE_NOT = re.compile(r'^(?:از\s+روی|از\s+نسخه|کتابی|کتاب\s+در\s|تذکر|نام\s+مؤلف)')
AUTOGRAPH_RE = re.compile(r'^(?:کاتب\s*=\s*)?(?:مؤلف|مولف|مصنف|ناظم|شارح|مترجم|جامع)(?:\s|$|\()')
FLAG_WORDS = {'مصحح': 'corrected', 'تصحیح شده': 'corrected', 'محشی': 'marginal_notes', 'مذهب': 'illuminated',
              'مجدول': 'ruled', 'مصور': 'illustrated', 'مقابله شده': 'collated', 'عکسی': 'facsimile',
              'رکابه دار': 'catchwords', 'با رکابه': 'catchwords'}
# v1's flag rules (scripts/fankha_parser.py), which v2 had narrowed: the phase 3 comparison found 21k flags
# v1 set correctly and v2 did not. «مجدول» in the binding describes the binding, not ruled leaves; a gilt binding
# («جلد: تیماج مذهب») does count as «مذهب» (gold set), and «در حاشیه آمده» is not a glossed copy.
FLAG_RULES = [
    ('corrected', re.compile(r'مصحح|تصحیح\s+شده|تصحیح\s+دارد|تصحیح\s+و\s+مقابله')),
    ('marginal_notes', re.compile(r'محشی|حاشیه\s+دارد|(?:با|دارای)\s+حواشی|حواشی\s+(?:مختصر|فراوان|بسیار)')),
    ('ruled', re.compile(r'مجدول|(?:دارای\s+|با\s+)?کمند(?:[‌\s]کشی)?|جدول[‌\s]کشی|با\s+جدول|جدول\s+[^\s؛،]+\s+خطی')),
    ('catchwords', re.compile(r'رکابه[‌\s]?دار|با\s+رکابه|دارای\s+رکابه')),
    ('collated', re.compile(r'مقابله\s+(?:شده|گردیده|نموده|کردم)|تصحیح\s+و\s+مقابله|مقابل\s+کرده|(?:با|دارای)\s+(?:علامت|نشان(?:ی)?|امضای|امضا)?\s*(?:بلاغ|بلغ)|'
                            r'با\s+(?:نشان|عبارت)\s*«بلغ|(?:سه\s+بار|دو\s+مرتبه)\s+مقابله')),
    ('illuminated', re.compile(r'(?:(?:سرلوح|کتیبه|شمسه)\s+)?(?:مذهب|مرصع|زرین)(?!\s+(?:شیعه|حنفی|شافعی|مالکی|امامیه|جعفری|اهل\s+سنت))|'
                               r'تذهیب|طلاپوش|زرنگار|زرافشان|اکلیل|سر[‌\s]?لوح|طلااندازی|طلا\s+اندازی')),
    ('illustrated', re.compile(r'مصور|دارای\s+(?:تصاویر|عکس‌های\s+فتوگرافیک|نقاشی|نگاره)|با\s+(?:اشکال\s+هندسی|تصاویر)|مجلس\s+تصویر')),
    ('author_marginalia', re.compile(r'محشی\s+با\s+(?:نشان|علامت|رمز|امضاء|امضای)\s*«?منه|محشی\s+(?:از|به\s+خط)\s+(?:مؤلف|مولف)|'
                                     r'حاشیه(?:[‌\s]+های[ی‌]?)?\s+از\s+(?:مؤلف|مولف)|منه\s+(?:سلمه\s+الله|مد\s*ظله|دام\s*ظله|عفی\s+عنه|رحمه\s+الله|'
                                     r'قدس\s+سره|ایده\s+الله|حفظه\s+الله|دام\s+علوه|مد\s+عزه)|محشی\s+با\s+(?:نشان|رمز)[^؛]{0,40}«منه')),
]
BINDING_TEXT = re.compile(r'جلد\s*:[^؛\[]*')
COMMISSION_RE = re.compile(r'^(?:جهت|به\s+جهت|به\s+سفارش|بنا\s+بر\s+(?:خواهش|درخواست|فرمایش|امر)|حسب\s*(?:ال)?فرمایش|حسب‌(?:ال)?فرمایش|به\s+دستور|حسب\s*الامر|حسب‌الامر|به\s+امر|به\s+فرمایش|به\s+خواهش|به\s+درخواست|برای)\s+(?P<v>.+)$')
PORTION_RE = re.compile(r'^(?P<n>.*?)\s*\((?P<p>[^()]*(?:ورق|برگ|صفحه|جلد|بخش|دفتر|جزء|جزو)[^()]*)\)$')
SIMPLE_LABELS = [('paper', r'کاغذ'), ('binding', r'جلد'), ('dimensions', r'اندازه'),
                 ('text_dimensions', r'(?:ابعاد|اندازه)\s*متن'), ('defects', r'افتادگی'), ('format', r'قطع'),
                 ('donor', r'(?:واقف|وقف|تاریخ\s+وقف)'), ('ownership', r'(?:تملک|تملکات)'), ('seals', r'(?:مهر|مهرها)')]
LIST_FIELDS = ('ownership', 'seals', 'acquisition')
ACQ_RE = re.compile(r'^(?P<k>اهدایی|اهدائی|خریداری|انتقالی|واگذاری|امانی)(?:\s+از)?\s*:?\s*(?P<v>.*)$')
DATE_FRAG = re.compile(r'^(?:\d{1,2}\s+)?(?:فروردین|اردیبهشت|خرداد|تیر|مرداد|شهریور|مهر|آبان|آذر|دی|بهمن|اسفند|محرم|صفر|'
                       r'ربیع\S*|جمادی\S*|رجب|شعبان|رمضان|شوال|ذی\S*|ذو\S*)(?:\s+\S+)?(?:\s+\d{3,4})?\s*[قشم]?$'
                       r'|^(?:به\s+تاریخ\s+)?\d{3,4}\s*[قشم]?$|^\d{4}/\d{1,2}/\d{1,2}$')
SIMPLE_RE = [(f, re.compile(r'^' + p + r'\s*:\s*(?P<v>.*)$')) for f, p in SIMPLE_LABELS]


def new_copy() -> Dict[str, Any]:
    return {'key': {'seq': None, 'ordinal': None}, 'provenance': None, 'city': None, 'library': None,
            'shelfmark': None, 'incipit': None, 'explicit': None, 'extra_incipits': [], 'contents_scope': None,
            'copy_description': None, 'notes': [], 'script_raw': None, 'scripts': [], 'scribes': [],
            'is_autograph': False, 'autograph_hedge': None, 'no_scribe': False, 'copy_date': None,
            'undated': False, 'copy_place': None, 'commissioned_by': None, 'folios': None, 'lines': None,
            'lines_note': None, 'text_dimensions': None, 'dimensions': None, 'paper': None, 'binding': None,
            'defects': None, 'format': None, 'donor': None, 'ownership': [], 'seals': [], 'acquisition': [],
            'flags': [], 'original_copy': None,
            'other_listings': [], 'catalog_citation': None, 'unparsed': [], 'raw_text': None}


def add_flag(c, f):
    if f not in c['flags']:
        c['flags'].append(f)


def flag_chunk(c, chunk) -> bool:
    """Chunks that are only flag words («مصحح»، «مذهب و مجدول») set flags and are consumed."""
    words = [w for w in re.split(r'\s*(?:،|\s+و\s+)\s*', chunk) if w]
    hits = [FLAG_WORDS.get(w) for w in words]
    if words and all(hits):
        for h in hits:
            add_flag(c, h)
        return True
    for k, f in FLAG_WORDS.items():
        if re.search(r'(?:^|\s)' + k + r'(?:\s|$|،)', chunk):
            add_flag(c, f)
    return False


def parse_ie_line(c, text: str, tag_at: Optional[int] = None) -> Optional[str]:
    """Parse an incipit/explicit line. Returns the physical tail if one is glued on the same line.

    When a page tag stood between the explicit and that tail, the text after the tag is a lost line of
    its own (copy description or note), not part of the explicit."""
    tail = None
    m = re.search(r'\s*؛?\s*(?=(?:خط\s*:\s*[^،؛]+[،؛]\s*(?:کا\s*:|کاتب\s*=|بی[‌ ]?کا|بی[‌ ]?تا|تا\s*:)|'
                  r'کا\s*:\s*[^،؛:]{2,80}،\s*(?:تا\s*:|بی[‌ ]?تا)|'
                  r'بی[‌ ]?کا\s*،\s*(?:تا|بی)))', fa(text))   # «كا:»، «بى‌كا»: Arabic letter forms (fahares step 14.147)
    if m and m.start() > 0:
        text, tail = text[:m.start()], text[m.end():]
        # a page tag between the explicit and the tail: the text after it is a lost line of its own. In about one in
        # ten it is the explicit running on; a narrower rule kept the cataloguer's prose instead (step 14.147), so
        # those lines are for the text file (fahares backlog item 124)
        if tag_at and 0 < tag_at < len(text) and not IE_SPLIT.search(text[tag_at:]):
            text, tail = text[:tag_at], text[tag_at:].strip() + '؛ ' + tail
    parts = []
    for part in IE_SPLIT.split(text):
        if re.match(r'^آغاز(?:\s+(?:نسخه|کتاب|متن))?\s*:', part):
            parts += BARE_EXPLICIT.split(part, maxsplit=1)
        else:
            parts.append(part)
    for part in parts:
        pm = IE_START.match(part)
        if not pm:
            continue
        lab, val = ' '.join(pm.group('l').split()), part[pm.end():].strip()
        val = val.rstrip(' ؛،') or val                # an empty value keeps its mark, so the next line continues it
        sub = None
        lm = re.match(r'^((?:آغاز|انجام)\s+[^:؛«»\d]{2,25}?)\s*:\s*', val)
        if lm and lab in ('آغاز', 'انجام') and val[lm.end():].strip():         # «آغاز: آغاز قصیده نخست: …» names which part it is
            sub, val = lm.group(1), val[lm.end():]
        sm = re.match(r'^برابر\s*(\d)?$', val)
        ref = re.match(r'^برابر\s+(?:با\s+)?(?P<r>(?:جلد|ج|مجلد|قسمت|بخش|دفتر|ربع|کتاب|مقدمه|دیباچه|متن|نسخه|شماره|ش)\b.{0,40})$', val)
        same = bool(sm)
        rec = {'text': None if same or ref else val, 'same_as_work': same}
        if sm and sm.group(1):
            rec['same_as_work_n'] = int(sm.group(1))     # «برابر2»: the work's second incipit/explicit
        if ref:
            rec['same_as_ref'] = ref.group('r').strip()  # «برابر جلد 6»: same as that part, not the text itself
        if sub:
            rec['label'] = sub
        if lab in ('آغاز', 'آغاز نسخه'):
            if c['incipit'] is None:
                c['incipit'] = rec
            else:
                c['extra_incipits'].append({'label': lab, **rec})
        elif lab in ('انجام', 'انجام نسخه'):
            if c['explicit'] is None:
                c['explicit'] = rec
            else:
                c['extra_incipits'].append({'label': lab, **rec})
        elif lab == 'آغاز و انجام':
            c['incipit'] = c['incipit'] or dict(rec)
            c['explicit'] = c['explicit'] or dict(rec)
        else:
            c['extra_incipits'].append({'label': lab, **rec})
            if lab.startswith('آغاز') and c['incipit'] is None:
                c['incipit'] = {'text': val, 'same_as_work': same}
    return tail


def fa(s: str) -> str:
    """Persian letter forms, for matching only (values keep the printed form)."""
    return s.replace('ك', 'ک').replace('ي', 'ی').replace('ى', 'ی')


def classify_leading(c, seg: str, hetero: bool):
    for part in [p for p in split_outside(seg, '؛') if p]:
        om = ORIG_RE.match(part)
        if om:
            set_original(c, om.group('v'))
        elif part.startswith('همان نسخه') and not c['notes'] and len(part) < 30:
            c['notes'].append({'type': 'same_as_previous', 'text': part, 'hedge': None})
        elif SCOPE_RE.search(fa(part)) and not SCOPE_NOT.match(fa(part)) and c['contents_scope'] is None:
            head, sep, rest = part.partition('، ')
            if sep and re.search(r'(?:^|\s)(?:که|است|می‌|نمی‌)', rest) and not re.match(r'^\d+\.', rest) \
                    and not SCOPE_RE.search(rest):
                c['contents_scope'] = head
                c['notes'].append({'type': 'remark', 'text': rest, 'hedge': None})
            else:
                c['contents_scope'] = part
        elif hetero and c['copy_description'] is None:
            c['copy_description'] = part
        elif not flag_chunk(c, part):
            v, h = split_hedge(part)
            c['notes'].append({'type': 'remark', 'text': part, 'hedge': h})


def set_original(c, v: str):
    v = v.strip()
    if v.startswith('همان نسخه'):
        c['original_copy'] = {'kind': 'previous', 'raw': v, 'previous_seq': None}
    else:
        c['original_copy'] = {'kind': 'external', 'raw': v, 'previous_seq': None}
    add_flag(c, 'facsimile')          # in Fankha «نسخه اصل:» is how a photo copy names its original (ruling 8)


def parse_scribe(c, v: str):
    v = v.strip()
    # «مؤلف (؟)»: the copy may be the author's own, with doubt
    bare, bare_hedge = split_hedge(v)
    if bare:
        bare = re.sub(r'^به\s+خط\s+', '', bare).strip()
        bare = re.sub(r'^(?:گرد\s*آورنده|گردآورنده|جامع|خود\s+(?:مؤلف|مولف|مصنف))$', 'مؤلف', bare)
    if bare and AUTOGRAPH_RE.match(bare):
        c['is_autograph'], c['autograph_hedge'] = True, bare_hedge
        return
    name, hedge = split_name_hedge(v)
    if name:
        name = re.sub(r'^به\s+خط\s+', '', name).strip()
    if not name:
        return
    portion = None
    pm = PORTION_RE.match(name)
    if pm:
        name, portion = pm.group('n').strip(), pm.group('p').strip()
    c['scribes'].append({'name': name, 'hedge': hedge, 'portion': portion})


NOTE_VERB = re.compile(r'(?:^|\s)(?:است|شده|دارد|کرده|نوشته|آمده|می[‌ ]?\S+|که|را)(?:\s|$)')


def is_fragment(ch: str) -> bool:
    """A date, a name, a seal legend or a seal shape continuing the provenance field before it."""
    if DATE_FRAG.match(ch) or re.match(r'^«[^»]+»(?:\s*\([^)]*\))?$', ch) or re.match(r'^\((?:مربع|بیضی|دایره|مستطیل|\S+)\)$', ch):
        return True
    return len(ch.split()) <= 7 and ':' not in ch and not NOTE_VERB.search(ch) and not re.search(r'\d{3,4}\s*گ', ch)


_MONTH = (r'(?:فروردین|اردیبهشت|خرداد|تیر|مرداد|شهریور|مهر|آبان|آذر|دی|بهمن|اسفند|محرم|صفر|ربیع\s*\S+|جمادی\s*\S+|جمیدی\s*\S+|'
          r'رجب|شعبان|رمضان|شوال|ذی\s?\S+|ذو\s?\S+)')
_WEEKDAY = r'(?:(?:یک|دو|سه|چهار|پنج)\s*[‌ ]?\s*شنبه|شنبه|جمعه|آدینه)'
CENTURY_CHUNK = re.compile(r'^(?:(?:اواخر|اوایل|اواسط|حدود|نیمه\s+(?:اول|دوم))\s+)?(?:قرن|سده)\s*\d{1,2}(?:\s*(?:و|-|–|یا)\s*\d{1,2})?\s*(?:ق|قمری|هجری)?$')
# a whole date with its year: «پنج‌شنبه 9 رجب 907», «رجب 1200ق», «10 جمادی الثانی 1074ق»
DATE_CHUNK = re.compile(r'^(?:' + _WEEKDAY + r'\s+)?(?:\d{1,2}\s+)?(?:(?:از|ماه|شهر|غره|سلخ|اوایل|اواخر|اواسط|دهه\s+\S+)\s+)?' + _MONTH
                        + r'(?:\s+(?:سال|سنه))?\s+\d{3,4}\s*(?:ق|ش|م|قمری|شمسی)?$')
YEAR_CHUNK = re.compile(r'^(?P<y>\d{3,4})\s*(?:ق|قمری)?$')
DIMS = r'[\d/]+\s*[×xX*]\s*[\d/]+(?:\s*[×xX*]\s*[\d/]+)?\s*(?:سم|سانتی\s*متر)?'
BARE_LABELS = {'کاغذ': 'کاغذ', 'جلد': 'جلد', 'جا': 'جا', 'نوع جلد': 'جلد'}
LINES_QUALIFIER = r'(?:متن|جمعاً|جمعا|مجموعاً|مجموعا|حدود|غالباً|غالبا|بعضاً|بعضا|اکثراً|اکثرا|معمولاً|معمولا|میانگین)'


def is_date_chunk(ch: str) -> bool:
    return bool(CENTURY_CHUNK.match(ch) or DATE_CHUNK.match(ch))


FIX_LOG: Optional[list] = None      # set by fankha_label_fixes.py: every repair, as (line, kind, old, new)
FIX_LINE: Optional[int] = None
# a label that is the catalogue's own wording, not a slip: the text keeps it
FIX_NOT = re.compile(r'^(?:نوع\s+جلد|«?اندازه\s+جلد|تعداد|بی[‌ ]?تا\s*:|بی\s*کاتب)|سطری')


def log_fix(kind: str, old: str, new: str):
    if FIX_LOG is not None and old != new:
        FIX_LOG.append((FIX_LINE, kind, old, new))


def repair_chunk(ch: str) -> List[str]:
    out = _repair_chunk(ch)
    if out != [ch] and not FIX_NOT.search(ch):
        log_fix('chunk', ch, '، '.join(out))
    return out


def _repair_chunk(ch: str) -> List[str]:
    """A chunk whose label lost its mark or was misprinted, as the chunk(s) the catalogue meant (2.4.0): «بی‌کا تا قرن
    13», «تا رجب 1200ق», «اندازه 11×17سم», «ادنازه: 14×22سم», «نوع جلد: تیماج», «: جلد تیماج», «29سط (10×20)», «19 س»."""
    m = re.match(r'^بی[‌ ]?کا\s+(?P<r>بی[‌ ]?تا|تا\s*:?\s*\S.*)$', ch)
    if m and (rest := _repair_chunk(m.group('r'))) and (rest != [m.group('r')] or re.match(r'^(?:بی[‌ ]?تا$|تا\s*:)', m.group('r'))):
        return ['بی‌کا'] + rest
    m = re.match(r'^تا\s+(?P<v>\S.*)$', ch)
    if m and (is_date_chunk(m.group('v')) or YEAR_CHUNK.match(m.group('v'))):
        return ['تا: ' + m.group('v')]
    # «کاغذ: دولت آبادی نخودی جلد تیماج مشکی», «کاغذ سپاهانی جلد: تیماج»: the binding run on with no «،»
    m = re.match(r'^کاغذ\s*:?\s*(?P<p>[^:،؛]{2,40}?)\s+جلد\s*:?\s*(?P<b>[^:]{2,})$', ch)
    if m and not re.search(r'(?:^|\s)و$', m.group('p')):        # not «کاغذ و جلد: …», which speaks of both
        return ['کاغذ: ' + m.group('p'), 'جلد: ' + m.group('b')]
    # «348گ 21 سطر (10×21)», «99گ 15 سطر»: the leaves and the lines with no «،»
    m = re.match(r'^(?P<f>\d[\d/]*\s*(?:گ|برگ|ص)(?:\s*\([^()]*\))?)\s+(?P<l>\d+(?:\s*[-–]\s*\d+)?\s*سطر(?:\s*\([^()]*\))?)$', ch)
    if m:
        return [m.group('f'), m.group('l')]
    m = re.match(r'^کا\s+(?P<v>[^\d:=]{5,})$', ch)
    if m and len(m.group('v').split()) >= 2 and not NOTE_VERB.search(re.sub(r'(?:^|\s)میر\S*', ' ', m.group('v'))):
        return ['کا: ' + m.group('v')]
    m = re.match(r'^تا\s+(?P<h>احتمالاً|احتمالا|حدود(?:\s+سال)?|ظاهراً|گویا)\s+(?P<v>\S.*)$', ch)      # «تا حدود سال 1103ق»
    if m and (is_date_chunk(m.group('v')) or YEAR_CHUNK.match(m.group('v'))):
        return ['تا: ' + m.group('h') + ' ' + m.group('v')]
    m = re.match(r'^بی[‌ ]?تا\s*:\s*(?P<v>\S.*)$', ch)
    if m and is_date_chunk(m.group('v')):
        return ['بی‌تا (' + m.group('v') + ')']
    if re.match(r'^بی\s*کاتب$', ch):
        return ['بی‌کا']
    m = re.match(r'^«?(?:اندازه|ادنازه|انداز|اندزه|اندازده)(?:\s+جلد)?\s*:?\s*(?P<v>' + DIMS + r')$', ch)
    if m:
        return ['اندازه: ' + m.group('v')]
    m = re.match(r'^(?:نوع\s+جلد\s*:|:\s*جلد)\s*(?P<v>\S.*)$', ch)
    if m:
        return ['جلد: ' + m.group('v')]
    m = re.match(r'^:\s*کاغذ\s+(?P<v>\S.*)$', ch)
    if m:
        return ['کاغذ: ' + m.group('v')]
    m = re.match(r'^تعداد\s+(?:صفحات|برگ‌ها|اوراق)\s*:\s*(?P<v>\d.*)$', ch)
    if m:
        return [m.group('v')]
    m = re.match(r'^(?P<q>' + LINES_QUALIFIER + r'\s+)?(?P<n>\d+(?:\s*[-–]\s*\d+)?)\s*(?:سطری|سط|س)(?=\s*\(|\s*$)(?P<r>.*)$', ch)
    if m:
        return [(m.group('q') or '') + m.group('n') + ' سطر' + m.group('r')]
    return [ch]


GLUED_LEAVES = re.compile(r'\s+(?P<v>\d[\d/]*\s*(?:گ|برگ|ص)(?:\s*\([^()]*\))?)\s*$')
WEEKDAY = re.compile(r'(?:یک|دو|سه|چهار|پنج)\s*[‌ ]?\s*شنبه|شنبه|جمعه|آدینه')


CONTINUES: Optional[Dict[str, str]] = None      # note id (sha1 of its text, 12 hex) → the field a model read it as the rest of
# the field's name in the decisions → the parser's `last` after that field's value. A second scribe waits for its own
# step; lines, folios, a size and the incipit and explicit are not read here.
CONT_LAST = {'date': 'date', 'binding': 'binding', 'paper': 'paper', 'place': 'place', 'ownership': 'ownership',
             'seal': 'seals', 'endowment': 'donor'}
MORE_DATES = re.compile(r'^(?:\d{3,4}\s*(?:ق|ش|م)?)(?:\s*(?:و|-|–)\s*\d{3,4}\s*(?:ق|ش|م)?)*$')


def continues(ch: str) -> Optional[str]:
    global CONTINUES
    if CONTINUES is None:
        CONTINUES = {}
        path = os.path.join(ROOT, 'reconciliations', 'fankha_note_types.jsonl')
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                for line in f:
                    if '"c"' in line:
                        r = json.loads(line)
                        CONTINUES[r['id']] = r['c']
    return CONT_LAST.get(CONTINUES.get(hashlib.sha1(ch.encode()).hexdigest()[:12]))


def continued_field(ch: str) -> Optional[str]:
    continues(ch)
    return CONTINUES.get(hashlib.sha1(ch.encode()).hexdigest()[:12])


def join_field(c, field: str, ch: str) -> bool:
    """The piece joins the field whose value it stands right after (2.5.0)."""
    # another field run on with no mark («کاغذ: دولت، آبادی جلد مقوایی…», «واقف: …، 25 دی 1368. کاغذ: نخودی») is a slip of
    # the text, to be put right there
    if field in ('paper', 'donor', 'place') and re.search(r'(?:جلد|کاغذ|خط)\s*:|(?:^|\s)جلد\s|\d\s*(?:گ|ص)(?:\s|$)|[\[\]]', ch):
        return False
    if re.search(r'\d\s*سطر|اندازه\s*:', ch):          # «جلد: تیماج، مشکی 24 سطر (14×24) اندازه: 19×32 سم»
        return False
    if field == 'date':
        d = c['copy_date']
        if not d:
            return False
        bare = re.sub(r'\s*\([^()]*\)\s*$', '', ch)
        # a second date after a dated one: «تا: 1072، 1092», «تا: 10 صفر 1352ق، خرداد 1312ش»; the first still dates the
        # copy (century and year stay). After a century alone it is a remark, or the year would stand for the copy's:
        # «تا: قرن 11، 1226ق (تاریخ نونویسی)»
        if (is_date_chunk(bare) or MORE_DATES.match(bare)) and re.search(r'\d{3,4}', d['raw']):
            d['raw'] += '، ' + ch
        else:                                                   # «تا: قرن 12، در عصر مؤلف»
            d['note'] = (d['note'] + '، ' if d.get('note') else '') + ch
    elif field == 'place':
        if not c['copy_place']:
            return False
        c['copy_place']['v'] += '، ' + ch
    elif field in LIST_FIELDS:
        if not c[field]:
            return False
        c[field][-1] += '، ' + ch
    else:
        if not c[field]:
            return False
        c[field] += '، ' + ch
    return True


SCRIBE_PART = r'(?:بخش|نیمه|جزء|جزو|جلد)\s+\S+'
SCRIBE_LEAD = re.compile(r'^(?:و\s+)?(?:' + SCRIBE_PART + r'\s*:?\s*|(?:ما\s*)?بقی[هی]?\s+(?:نیز\s+)?)?(?:به\s+(?:خط|قلم)\s+)?(?:(?:نسخ|نستعلیق)\s+)?')
SCRIBE_DATED = re.compile(r'^(?P<n>.+?)\s+(?P<d>(?:در|به[\s‌]*سال|به\s+تاریخ|سال|از)\s+.*\d.*)$')
SCRIBE_PORTION = re.compile(r'جزء|جزو|جلد|بخش|کتاب|پایان|آخر|نیمه|(?:^|\s)تا\s|^کاتب\s|سوره|مشیخه')
SCRIBE_SAME = re.compile(r'^(?:ابن|بن|فرزند|پسر|ولد|سبط|نجل)\s')
SCRIBE_ABOUT = re.compile(r'^(?:(?:و\s+)?\S+(?:\s\S+)?\s+(?:ال)?(?:مسکن|مولد|اصل)(?:\s|$)|ساکن|از\s+(?:دهات|اهالی|شاگردان|نوادگان|طایفه)|که\s|مشهور\s+به|ملقب\s+به|معروف\s+به|متخلص\s+به)')
SCRIBE_NOT = re.compile(r'عکس|قطعه|نامه|ادامه|دستور|تمامی|چند\s+کاتب|همه\s+به|[\[\]«»]|(?:^|\s)تا\s*:?\s*(?:\S+\s+){0,3}\d|:')
SCRIBE_HEDGE = re.compile(r'\s*\((گویا|احتمالاً|احتمالا|ظاهراً|ظاهرا|؟|\?)\)$|\s*([؟?])$')


def scribe_list(c) -> bool:
    """A list of hands, as an album of calligraphy has: «کا: احمد نیریزی در 1134ق، محمد شفیع حسینی، درویش عبدالمجید…»"""
    return len(c['scribes']) > 1 or bool(re.search(r'\sدر\s+\d{3,4}', c['scribes'][-1]['name']))


def join_scribe(c, ch: str) -> bool:
    """A piece a model read as the rest of the scribe, standing after a scribe or the date that follows one (2.6.0):
    the copy's next scribe, more of the last scribe's name, or a remark on him. What is not clearly one of these
    stays a note."""
    last = c['scribes'][-1]
    bare = re.sub(r'\s*\([^()]*\)\s*$', '', ch)
    if not PERSIAN_LETTER.search(ch) or len(ch) < 3:
        return False
    if is_date_chunk(bare) or MORE_DATES.match(bare):                  # «…(پایان سوره نساء)، شعبان 1039ق»: his date
        last['note'] = (last['note'] + '، ' if last.get('note') else '') + ch
        return True
    # «…(جزء دوم)، سه‌شنبه ششم جمادی الاول 865», «…، سال 1255», «…، در نجف اشرف»: when and where he wrote
    if re.match(r'^(?:' + _WEEKDAY + r'\s|سال\s+\d|در\s|ظاهراً\s+در\s)', ch) and not SCRIBE_NOT.search(ch):
        last['note'] = (last['note'] + '، ' if last.get('note') else '') + ch
        return True
    if SCRIBE_ABOUT.match(ch):                                         # «ساکن قریه کلنکانه»
        last['note'] = (last['note'] + '، ' if last.get('note') else '') + ch
        return True
    if SCRIBE_SAME.match(ch):                                          # «…، ابن ابوطالب بن کربلائی اسماعیل»
        last['name'] += '، ' + ch
        return True
    lead = SCRIBE_LEAD.match(ch)
    body = ch[lead.end():].strip()
    # «میر علی کاتب», «میرزا حسن» are names, not «می…» verbs
    if not body or SCRIBE_NOT.search(body.split('(')[0]) or NOTE_VERB.search(re.sub(r'(?:^|\s)میر\S*', ' ', body)) or re.match(r'^\d', body):
        return False
    hedge = None
    hm = SCRIBE_HEDGE.search(body)
    # a final «؟» is a doubt about reading the name, which keeps it (split_name_hedge)
    if hm and (hm.group(1) or hm.group(2)) not in ('؟', '?'):
        hedge, body = hm.group(1) or hm.group(2), body[:hm.start()].strip()
    portion = remark = None
    pm = re.match(r'^(?P<n>.*?)\s*\((?P<p>[^()]*)\)\s*(?P<r>.*)$', body)
    if pm and pm.group('n'):
        body, inner = (pm.group('n') + ' ' + pm.group('r')).strip(), pm.group('p').strip()
        if SCRIBE_PORTION.search(inner):
            portion = inner
        else:
            remark = inner
    part = re.match(r'^(?:و\s+)?(' + SCRIBE_PART + r')', ch)
    if part and not portion:
        portion = part.group(1).rstrip(' :')
    note = None
    dm = SCRIBE_DATED.match(body)
    if dm:
        body, note = dm.group('n').strip(), dm.group('d').strip()
    elif re.search(r'\d|قرن', body):                 # «سید محمد حسینی 27 محرم 1092ق»: the date with no «در»
        words = body.split()
        for i in range(1, len(words)):
            tail = ' '.join(words[i:])
            if is_date_chunk(tail) or MORE_DATES.match(tail):
                body, note = ' '.join(words[:i]), tail
                break
        else:
            return False
    if not body or len(body.split()) > 12 or re.search(r'\d', body):
        return False
    # «کا: رفسنجانی، یوسف (گویا)», «کا: استرآبادی، محمد حسین بن محمدمؤمن»: the nisba first, as an index writes a name
    if len(c['scribes']) == 1 and re.fullmatch(r'\S+ی', last['name']) and not last['portion'] and not lead.group(0) and not note:
        last['name'] += '، ' + body
        last['hedge'] = last['hedge'] or hedge
        last['portion'] = portion
        if remark:
            last['note'] = remark
        return True
    # the copy's next scribe: one of a list of dated or parted hands, a hand named with its part, or a name after «و»
    listed = len(c['scribes']) > 1 or last['portion'] or re.search(r'\sدر\s+\d{3,4}', last['name']) or last.get('note')
    if remark or not (listed or lead.group(0) or note or portion):
        return False
    new = {'name': body, 'hedge': hedge, 'portion': portion}
    if note:
        new['note'] = note
    c['scribes'].append(new)
    return True


SHIFT_WORD = r'(?:زیبا|خوش|خوب|تحریری|عالی|ممتاز|متوسط|پخته|جلی|خفی|ریز|درشت|کوچک|بزرگ)'
# «خط: نسخ ،خوش بی‌کا», «کا: محمد تقی ،آشتیانی تا 15 ربیع الثانی 1266ق», «جلد تیماج ،مشکی 348گ»: the «،» stands one word
# early, before the last word of the value instead of after it
SHIFTED = re.compile(r'(?P<w>[^\s،؛:]+)(?P<k>:)? ،(?P<b>[^\s،؛:]+(?:\s(?!بی[‌ ]?کا|تا\s|کا\s|جلد\s)[^\s،؛:\d]+)?)(?P<c>:)?\s+'
                     r'(?=(?:بی[‌ ]?کا(?:\s|$|،|؛)|تا\s*:?\s*\S|کا\s+\S|جلد\s*:?\s*\S|\d[\d/]*\s*(?:گ|ص|برگ|سطر)))')
SHIFTED_WORD = re.compile(r'(?P<w>[^\s،؛:]+) ،(?P<b>' + SHIFT_WORD + r')(?=\s*[،؛]|\s*$)')
SHIFT_LABELS = ('کاغذ', 'جلد', 'کا', 'خط', 'جا')


def unshift(text: str) -> str:
    """The physical line with each «،» that stands one word early put after that word (2.7.0); every place is logged
    for the text file."""
    def moved(m):
        # «خط: نسخ کا ،شهدی …»: a label with no «،» before it either is left as it is
        if m.group('w') in SHIFT_LABELS and m.string[:m.start()].rstrip()[-1:] not in ('', '،', '؛'):
            return m.group(0)
        new = (m.group('w') + (': ' if m.group('w') in SHIFT_LABELS else ' ') + m.group('b') + '، ')
        log_fix('chunk', m.group(0).strip(), new.strip())
        return new

    def joined(m):
        new = m.group('w') + (': ' if m.group('w') in SHIFT_LABELS else ' ') + m.group('b')
        log_fix('chunk', m.group(0), new)
        return new
    return SHIFTED_WORD.sub(joined, SHIFTED.sub(moved, text))


def parse_physical(c, text: str):
    text = unshift(text)
    last = None                      # the field an unlabelled chunk may continue
    for gi, group in enumerate(split_outside(text, '؛')):
        carry, last = last, None     # the field the group before ended on
        pending = None               # a label printed as a chunk of its own («کاغذ ،اصفهانی»): the next chunk is its value
        chunks = [r for chunk in lines_apart(split_outside(group, '،')) if chunk for r in repair_chunk(chunk.strip(' .'))]
        for ci, chunk in enumerate(chunks):
            if not chunk:
                continue
            ch = chunk.strip(' .')
            if pending:
                if not re.match(r'^[^:،؛]{1,14}:', ch):
                    log_fix('bare', pending, ch)
                    ch = pending + ': ' + ch
                pending = None
            elif ch in BARE_LABELS:
                pending = BARE_LABELS[ch]
                continue
            lm = re.match(r'^[^:؛،]{1,12}(?::|$)', ch)          # a label printed with Arabic letter forms («كا:»، «بى‌تا»)
            if lm and re.search('[كيى]', lm.group(0)):
                ch = fa(ch[:lm.end()]) + ch[lm.end():]
            m = re.match(r'^خط\s*:\s*(?P<v>.*)$', ch)
            if m:
                c['script_raw'] = m.group('v').strip()
                c['scripts'] = parse_scripts(c['script_raw'])
                last = 'script'
                continue
            m = re.match(r'^خط\s+(?P<v>[^:]{2,40})$', ch) if c['script_raw'] is None and 'چلیپا' not in ch else None
            if m and (any(s['type'] for s in parse_scripts(m.group('v'))) or len(m.group('v').split()) <= 3):
                c['script_raw'] = m.group('v').strip()
                c['scripts'] = parse_scripts(c['script_raw'])
                log_fix('chunk', ch, 'خط: ' + m.group('v').strip())
                last = 'script'
                continue
            m = re.match(r'^(?:کا|کاتب)\s*:\s*(?P<v>.*)$', ch) or re.match(r'^(?P<v>کاتب\s*=\s*.*)$', ch) \
                or ((km := re.match(r'^کا\s*=\s*(?P<v>.*)$', ch)) and re.match(r'^(?P<v>.*)$', 'کاتب = ' + km.group('v')))
            if m:
                parse_scribe(c, m.group('v'))
                last = 'scribe'
                continue
            if re.match(r'^بی[‌ ]?کا$', ch):
                c['no_scribe'], last = True, 'bika'
                continue
            m = re.match(r'^تا\s*:\s*(?P<v>.*)$', ch)
            if m:
                v, h = split_hedge(m.group('v'))
                cent, sort_y, _ = parse_date_triad(v)
                c['copy_date'] = {'raw': v, 'hedge': h, 'century': cent, 'sort_year': sort_y}
                last = 'date'
                continue
            m = re.match(r'^بی[‌ ]?تا\s*(?:\((?P<g>[^)]*)\))?$', ch)
            if m:
                c['undated'], last = True, 'bita'
                if m.group('g'):
                    c['notes'].append({'type': 'date_guess', 'text': m.group('g'), 'hedge': None})
                continue
            m = re.match(r'^جا\s*:\s*(?P<v>.*)$', ch)
            if m:
                v, h = split_hedge(m.group('v'))
                c['copy_place'] = {'v': v, 'hedge': h}
                last = 'place'
                continue
            m = re.match(r'^(?P<v>\d[\d/]*\s*(?:گ|برگ|ص)(?=\s|\(|$).*)$', ch)
            if m:
                # «86گ، 170ص»: a leaf count and a page count both stay; otherwise the later count wins
                bare = r'^\d+\s*(?:گ|برگ|ص)\s*(?:\([^()]*\))?$'
                if c['folios'] and re.match(bare, c['folios']) and re.match(bare, m.group('v')) \
                        and ('ص' in c['folios']) != ('ص' in m.group('v')):
                    c['folios'] += '، ' + m.group('v')
                else:
                    c['folios'] = m.group('v')
                last = 'folios'
                continue
            if last == 'folios' and re.match(r'^\([^()]*\d[^()]*\)$', ch):
                c['folios'] += ' ' + ch
                continue
            m = re.match(r'^(?:(?P<q>' + LINES_QUALIFIER + r')\s+)?(?P<n>\d+(?:\s*(?:[-–+]|و|تا|یا)\s*\d+)*\s*سطر)\s*(?:\((?P<d>[^)]*)\))?\s*(?P<r>.*)$', ch)
            if m:
                c['lines'] = m.group('n')
                if m.group('q') and m.group('q') not in ('متن', 'جمعاً', 'جمعا', 'حدود'):
                    c['lines_note'] = m.group('q')       # «غالباً 20 سطر»، «میانگین 15 سطر» (2.4.0)
                if m.group('d'):
                    c['text_dimensions'] = m.group('d')
                r = m.group('r').strip()
                dm = re.search(r'\s*\(([\d/\s×x*]+)\)$', r)
                if dm and not c['text_dimensions']:
                    c['text_dimensions'], r = dm.group(1).strip(), r[:dm.start()].strip()
                if r.strip(' سطر'):
                    c['lines_note'] = r
                last = None
                continue
            # «چلیپا», «سطور راسته و چلیپا», «چلیپا (10×15)», «چلیپا ابعاد متن: 10×15» (2.4.0: every short chunk of it)
            if re.search(r'سطور\s+چلیپا|چلیپایی|مختلف\s*السطر|مختلف\s*السطور', ch) \
                    or ('چلیپا' in ch and len(ch.split()) <= 6 and not NOTE_VERB.search(ch)):
                dm = re.search(r'\s*(?:\(([\d/\s×x*]+)\)|ابعاد\s+متن\s*:\s*([\d/\s×x*]+))$', ch)
                if dm:
                    c['text_dimensions'], ch = c['text_dimensions'] or (dm.group(1) or dm.group(2)).strip(), ch[:dm.start()].strip()
                c['lines_note'], last = ch, None
                continue
            hit = False
            for f, rx in SIMPLE_RE:
                m = rx.match(ch)
                if m:
                    v = m.group('v').strip()
                    # «جلد: تیماج سبز 11گ (16پ-27پ)», «کاغذ: فرنگی 60گ»: the leaf count glued to the paper or the
                    # binding with no «،» (fahares step 14.147)
                    lm = GLUED_LEAVES.search(v) if f in ('paper', 'binding') else None
                    if lm and lm.start() > 0:
                        v = v[:lm.start()].strip()
                        if not c['folios']:
                            c['folios'] = lm.group('v').strip()
                    if f in LIST_FIELDS:
                        c[f].append(v)
                    else:
                        c[f] = v
                    last, hit = f, True
                    break
            if hit:
                continue
            m = ACQ_RE.match(ch)
            if m:
                c['acquisition'].append(ch)
                last = 'acquisition'
                continue
            # «تا: 18 ربیع الثانی، 1268»: the year after the comma is the date's own; so is the date after a weekday
            # («تا: چهارشنبه، 2 جمادی الثانی 837ق») and the century after a date with no year («…الاول؟، قرن 11»)
            # (fahares step 14.147)
            if last == 'date' and c['copy_date'] and not re.search(r'\d{3,4}|قرن', c['copy_date']['raw']) \
                    and (re.match(r'^\d{3,4}\s*(?:ق|ش|م|قمری|شمسی|میلادی)?$', ch)
                         or (WEEKDAY.fullmatch(c['copy_date']['raw'].strip(' ،')) and re.match(r'^[^:؛]{0,40}?\d{3,4}\s*(?:ق|ش|م|قمری|شمسی|میلادی)\b', ch))
                         or re.match(r'^(?:اواخر\s+|اوایل\s+|اواسط\s+|نیمه\s+(?:اول|دوم)\s+)?قرن\s*\d{1,2}(?:\s*(?:و|-|–)\s*\d{1,2})?\s*(?:ق|قمری|هجری)?$', ch)):
                c['copy_date']['raw'] += '، ' + ch
                c['copy_date']['century'], c['copy_date']['sort_year'], _ = parse_date_triad(c['copy_date']['raw'])
                continue
            if last == 'date' and c['copy_date']:
                m = re.match(r'^((?:مطابق|برابر)\s+(?:با\s+)?.{0,40}?\d+\s*(?:ق|ش|م|قمری|شمسی|میلادی)(?=\s|$))\s*(.*)$', ch)
                if m:
                    c['copy_date']['raw'] += '، ' + m.group(1)
                    if not m.group(2):
                        continue
                    ch = m.group(2)
                elif re.match(r'^در\s+(?:زمان\s+)?(?:حیات|زندگی|زمان)\s+(?:مؤلف|مولف|مصنف|ناظم|شارح)', ch):
                    c['copy_date']['note'] = ch
                    continue
            # a size with its unit and no label, where the copy has none («…، 15 سطر (169×6/5)، 13×22سم») (2.4.0)
            if c['dimensions'] is None and re.match(r'^' + DIMS + r'$', ch) and re.search(r'سم|سانتی', ch):
                c['dimensions'], last = ch, 'dimensions'
                continue
            # a date with no «تا:» after the scribe or the script («کاتب = مؤلف، قرن 11ق», «کا: …، 1147») is the copy's;
            # after «بی‌تا» it is the cataloguer's estimate, as «بی‌تا (قرن 13)» is (2.4.0)
            # ...and so is a date that is a whole «؛» group of its own («بی‌تا؛ اوایل قرن 14؛»). A date after an owner, a
            # donor or an acquisition stays theirs.
            alone = last is None and len(chunks) == 1
            if c['copy_date'] is None and ((is_date_chunk(ch) and (last in ('scribe', 'bika', 'bita', 'script') or alone))
                                           or (last in ('scribe', 'bika') and (ym := YEAR_CHUNK.match(ch)) and 600 <= int(ym.group('y')) <= 1450)):
                if c['undated']:
                    if last == 'bita' or (alone and CENTURY_CHUNK.match(ch) and not any(n['type'] == 'date_guess' for n in c['notes'])):
                        c['notes'].append({'type': 'date_guess', 'text': ch, 'hedge': None})
                        continue
                else:
                    v, h = split_hedge(ch)
                    cent, sort_y, _ = parse_date_triad(v)
                    c['copy_date'] = {'raw': v, 'hedge': h, 'century': cent, 'sort_year': sort_y}
                    last = 'date'
                    continue
            m = COMMISSION_RE.match(ch)
            if m and last in ('place', 'date', 'scribe'):
                c['commissioned_by'], last = m.group('v').strip(), None
                continue
            # «جلد: تیماج سرخ، مجدول، ترنج و سرترنج»: an unlabelled chunk after the binding describes the binding
            # (a flag word there is the binding's, not the leaves')
            if last == 'binding' and not re.search(r'[:\d]', ch) and len(ch.split()) <= 8:
                c['binding'] += '، ' + ch
                continue
            if flag_chunk(c, ch):
                continue
            # unlabelled chunk: continuation of the previous field, or a note
            v, h = split_hedge(ch)
            if last == 'scribe' and c['scribes'] and not re.search(r'[\d:]', ch) and not h and not scribe_list(c) and (
                    len(ch.split()) <= 4 or ('،' not in c['scribes'][-1]['name'] and len(ch.split()) <= 7)):
                c['scribes'][-1]['name'] += '، ' + ch
                continue
            if last == 'script' and parse_scripts(ch) and all(s['type'] for s in parse_scripts(ch)) \
                    and len(ch.split()) <= 3:
                c['script_raw'] += '، ' + ch
                c['scripts'] = parse_scripts(c['script_raw'])
                continue
            if last in ('bika', 'bita') and h:
                c['notes'].append({'type': 'scribe_guess' if last == 'bika' else 'date_guess', 'text': v, 'hedge': h})
                continue
            if last in ('paper', 'binding') and not re.search(r':', ch) and len(ch.split()) <= 4 \
                    and not re.match(r'^(?:جلد|کاغذ)\s+\S', ch):       # «کاغذ ،اصفهانی، جلد مقوا»: the binding's own chunk
                lm = GLUED_LEAVES.search(ch)                           # «جلد: تیماج، قهوه ای 4گ»
                if lm and lm.start() > 0:
                    c['folios'] = c['folios'] or lm.group('v').strip()
                    ch = ch[:lm.start()].strip()
                c[last] += '، ' + ch
                continue
            if last == 'folios' and re.match(r'^\d+\s*[-–]\s*\d+$', ch):
                c['folios'] += ' (' + ch + ')'
                continue
            if last == 'place' and c['copy_place'] and len(ch.split()) <= 5 and not re.search(r'[\d:]', ch):
                c['copy_place']['v'] += '، ' + ch
                continue
            if re.match(r'^کاغذ\s+\S', ch) and not c['paper']:
                c['paper'], last = ch[4:].strip(), 'paper'
                continue
            if re.match(r'^جلد\s+(?!\d)\S', ch) and not c['binding']:
                c['binding'], last = ch[3:].strip(), 'binding'
                continue
            if last in ('ownership', 'donor') and (re.match(r'^(?:با\s+مهر|با\s+تولیت|\d{3,4}\s)', ch)
                                                    or re.match(r'^\S+(?:\s+\S+)?\s+بن\s', ch)):
                if last == 'donor':
                    c['donor'] += '، ' + ch
                else:
                    c['ownership'][-1] += '، ' + ch
                continue
            if last in LIST_FIELDS + ('donor',) and is_fragment(ch):
                if last == 'donor':
                    c['donor'] += '، ' + ch
                elif c[last]:
                    c[last][-1] += '، ' + ch
                continue
            # a piece a model read as the rest of a field, standing right after that field's value (in its group, or
            # opening the next one: «کاغذ: شکری؛ فرنگی»), is that field's (2.5.0)
            at = last or (carry if ci == 0 else None)
            if at and continues(ch) == at and join_field(c, at, ch):
                last = at
                continue
            # …and one read as the rest of the scribe, after a scribe or the date of one, is his or the next hand's
            if c['scribes'] and ((last in ('scribe', 'date') and continued_field(ch) == 'scribe')
                                 or (last == 'scribe' and scribe_list(c))) and join_scribe(c, ch):
                last = 'scribe'
                continue
            c['notes'].append({'type': 'remark', 'text': ch, 'hedge': h})
            last = None


IE_IN_BODY = re.compile(r'^(?P<s>آغاز|انجام|پایان|آخر)(?:\s+(?:نسخه|موجود|کتاب|متن))?\s*:\s*(?P<v>\S.*)$')
IE_BROKEN_HEAD = re.compile(r'^آغاز[^:؛]{0,25}:\s*(?!برابر)\S')
IE_BROKEN_TAIL = re.compile(r'؛\s*انجام(?:\s+(?:نسخه|کتاب|متن))?\s*:?\s+\S')
IE_BOTH_BENT = re.compile(r'^(?:آغاز|آغا|آخا)\s+و\s+انجامک?\s*:?\s*(?=برابر)')
IE_BARE = re.compile(r'^(?P<s>آغاز|انجام)\s+(?P<v>[^:]{12,})$')
# what a description of the copy's state says, not the text itself: «آغاز در دیباچه و انجام در فصل 118 افتاده»
IE_BARE_PROSE = re.compile(r'افتاد|ندارد|(?:^|\s)(?:دارد|ناقص|است|نیست|شده|می‌شود|تا|برگ|صفحه|شماره)(?:\s|$)|انجام\s+در\s|^(?:در|از\s+حرف|نمط|مانند|همان)\s')
IE_BARE_NOT = re.compile(r'^(?:نسخه|کتاب|متن|رساله|جلد|دفتر|هر|آن|این|افتاده|افتادگی|ناقص|ندارد|موجود|ناتمام|تا|و\s+انجام|'
                         r'از\s+(?:باب|فصل|جلد|کتاب|مقاله|بخش|قسمت|اول|میان|وسط))(?:\s|$)')


def ie_marked(c, t: str, log: bool = True) -> str:
    global FIX_LOG
    if not log:
        keep, FIX_LOG = FIX_LOG, None
        try:
            return ie_marked(c, t)
        finally:
            FIX_LOG = keep
    """An incipit or explicit line printed without its «:», or with a bent label, as the line the catalogue meant
    (2.4.0): «آغاز و انجام برابر», «آغا و انجام: برابر», «آغاز حمد بیحد خدای را …؛ انجام یا اخیار …»."""
    if not t:
        return t
    if (bm := IE_BOTH_BENT.match(t)):
        log_fix('head', bm.group(0), 'آغاز و انجام: ')
    t = IE_BOTH_BENT.sub('آغاز و انجام: ', t, count=1)
    m = IE_BARE.match(t.split('؛')[0]) if not IE_START.match(t) else None
    side = {'آغاز': 'incipit', 'انجام': 'explicit'}
    if m and c[side[m.group('s')]] is None and not IE_BARE_NOT.match(m.group('v')) and len(m.group('v').split()) >= 3 \
            and not IE_BARE_PROSE.search(fa(m.group('v'))):
        log_fix('head', m.group('s') + ' ' + ' '.join(m.group('v').split()[:3]), m.group('s') + ': ' + ' '.join(m.group('v').split()[:3]))
        t = m.group('s') + ': ' + t[len(m.group('s')):].lstrip()
    if IE_START.match(t):            # «…؛ انجام و بمجرد بیعة رفع …»: the explicit after it, with no mark
        em = re.search(r'؛\s*انجام\s+(?P<v>[^:؛]{12,})$', t)
        if em and not IE_BARE_NOT.match(em.group('v')) and not IE_BARE_PROSE.search(fa(em.group('v'))):
            log_fix('explicit', 'انجام ' + ' '.join(em.group('v').split()[:3]), 'انجام: ' + ' '.join(em.group('v').split()[:3]))
            t = t[:em.start()] + '؛ انجام: ' + em.group('v')
    return t


def parse_copy(lines: List[Line], ordinal: int, hetero: bool) -> Dict[str, Any]:
    c = new_copy()
    c['key']['ordinal'] = ordinal
    c['provenance'] = {'page_start': lines[0].page_start, 'page_end': lines[-1].page_end,
                       'line_start': lines[0].no, 'line_end': lines[-1].no}
    c['raw_text'] = '\n'.join(l.text for l in lines if l.text)
    content = [l for l in lines if l.text]
    hm = copy_head(content[0].text)
    if hm:
        if hm.group('seq'):
            c['key']['seq'] = int(hm.group('seq'))
        # «،» parts city and library only in a bent heading («قم،فرهاد معتمد»); in a sound one it is inside the
        # library's name («مینوی، مجتبی»)
        loc = [p.strip() for p in re.split(r'[؛،]' if hm.re is COPY_HEAD_LOOSE else '؛', hm.group('loc'))]
        loc = loc[:1] + [p for p in loc[1:] if p]        # «؛ مجلس» keeps its empty city; «تهران؛ ؛ سپهسالار» its library
        if len(loc) == 1 and ' ' in loc[0] and hm.re is COPY_HEAD_LOOSE:      # «4 شیراز علامه طباطبائی؛ …»
            loc = loc[0].split(' ', 1)
        c['city'], c['library'] = loc[0], '؛ '.join(loc[1:]) or None
        shelf = hm.group('shelf').strip()
        # «شماره نسخه: 76 خط: نستعلیق، …»: the copy's description on the heading's line
        sm = re.search(r'\s(?=' + PHYS_LABEL + ')', shelf) if hm.re is COPY_HEAD_LOOSE or ' خط:' in shelf else None
        if sm:
            shelf, spill = shelf[:sm.start()].strip(), shelf[sm.end():].strip()
            content.insert(1, Line(content[0].no, spill, content[0].page_start, content[0].page_end, None))
        c['shelfmark'] = shelf or None
    rest = content[1:]
    if rest and c['shelfmark'] and c['shelfmark'].endswith(' و') and (sm := SHELF_MORE.match(rest[0].text)):
        c['shelfmark'] += ' ' + sm.group('s')
        rest[0] = Line(rest[0].no, rest[0].text[sm.end():], rest[0].page_start, rest[0].page_end, rest[0].tag_at)
    if rest:                                      # the closing bracket(s) are the catalogue citation
        last_text, cit = take_trailing_citation(rest[-1].text)
        if cit:
            c['catalog_citation'] = cit
            rest[-1] = Line(rest[-1].no, last_text, rest[-1].page_start, rest[-1].page_end, rest[-1].tag_at)
    merged: List[Line] = []
    for l in rest:
        if not l.text:
            continue
        if merged and re.match(r'^(?:آغاز|انجام)[^:؛]{0,25}:\s*$', merged[-1].text) and not IE_START.match(l.text):
            p = merged[-1]
            merged[-1] = Line(p.no, p.text + ' ' + l.text, p.page_start, l.page_end, None)
            continue
        # an incipit broken over two lines: the first has «آغاز:» and no explicit yet, the second runs on to «؛ انجام …»
        # («آغاز: … تبه روزگار ...⏎شرح: شکر سپاس …؛ انجام: و آنها را …») (2.8.0)
        if merged and IE_BROKEN_HEAD.match(merged[-1].text) and not IE_SPLIT.search(merged[-1].text) and not BARE_EXPLICIT.search(merged[-1].text) \
                and IE_BROKEN_TAIL.search(l.text) and not IE_START.match(l.text) and not PHYS_GROUP_START.match(fa(l.text)):
            p = merged[-1]
            merged[-1] = Line(p.no, p.text + ' ' + l.text, p.page_start, l.page_end, None)
            continue
        merged.append(l)
    rest = merged
    for l in rest:
        global FIX_LINE
        FIX_LINE = l.no
        t = ie_marked(c, l.text)
        if not t:
            continue
        if IE_START.match(t):
            tail = parse_ie_line(c, t, l.tag_at)
            if tail:
                parse_line_body(c, tail, hetero, None)
            continue
        parse_line_body(c, t, hetero, l.tag_at)
    body = ' '.join(l.text for l in rest if l.text and not IE_START.match(ie_marked(new_copy(), l.text, log=False)))
    leaves = BINDING_TEXT.sub(' ', body)
    for f, rx in FLAG_RULES:
        if rx.search(leaves if f == 'ruled' else body):
            add_flag(c, f)
    if 'author_marginalia' in c['flags']:
        add_flag(c, 'marginal_notes')
    if c['shelfmark'] and 'عکسی' in c['shelfmark']:
        add_flag(c, 'facsimile')
    if c['original_copy'] is None:                # a label the segments did not open with
        for l in rest:
            om = ORIG_IN.search(l.text)
            if om and om.group('v').strip():
                set_original(c, om.group('v').strip(' .،'))
                break
    kept = []
    for n in c['notes']:
        if n['type'] == 'remark':
            t = fa(n['text'])
            # «…، آغاز موجود: «کوشکها بر سر آنها …»، انجام: «نام آن ستونها است …»؛ واقف: …»: the copy's incipit or
            # explicit given inside its description, where the copy has none of its own (2.9.0). One more beside
            # «آغاز و انجام: برابر» is of a part or an annex, and stays a note.
            im = IE_IN_BODY.match(n['text'])
            if im:
                side = 'incipit' if im.group('s') == 'آغاز' else 'explicit'
                value = im.group('v').strip(' ،؛.')
                # one quotation and nothing after it, or plain text with no second label: «…»، انجام: «…» and «…» (دنباله
                # بحث را کاتب ننوشته) are the parts of a collection or carry a remark, and stay notes
                if value.startswith('«'):
                    value = value[1:-1].strip() if value.endswith('»') and value.count('«') == 1 and value.count('»') == 1 else ''
                elif re.search(r'[«»]|(?:آغاز|انجام|پایان)\s*\d*\s*:|^برابر', value):
                    value = ''
                if c[side] is None and len(value) >= 8 and not IE_BARE_PROSE.search(value[:40]):
                    c[side] = {'text': value, 'same_as_work': False}
                    continue
            am = ACQ_RE.match(t)
            if am:
                c['acquisition'].append(n['text'])
                continue
            hit = False
            for f, rx in SIMPLE_RE:
                m = rx.match(t)
                if m and f in LIST_FIELDS + ('donor',):
                    if f == 'donor':
                        c['donor'] = (c['donor'] + '، ' if c['donor'] else '') + n['text']
                    else:
                        c[f].append(m.group('v').strip())
                    hit = True
                    break
            if hit:
                continue
            n.update(classify_note(n['text']))
        kept.append(n)
    c['notes'] = kept
    if any(n.get('by_author') and n['type'] == 'marginalia' or n.get('by_author') and 'marginalia' in n.get('also', [])
           for n in c['notes']):
        add_flag(c, 'author_marginalia')
    if c['scribes'] or c['is_autograph']:
        c['no_scribe'] = c['no_scribe'] and not c['scribes']
    return c


def parse_line_body(c, t: str, hetero: bool, tag_at: Optional[int]):
    m = None
    for gm in PHYS_GROUP_START.finditer(fa(t)):            # «كا:» is «کا:» (fa keeps every offset)
        m = gm
        break
    # «…؛ کاتب: اسمعیل بن مجد الدین، تا: ذیحجه 1036ق؛ افتادگی: آغاز»: the scribe's group opens the copy's own line
    # before the label that follows it (2.8.0), as it does where no label follows (2.4.0)
    if (gm := PHYS_GROUP_LOOSE.search(fa(t))) and (m is None or gm.start() < m.start()) \
            and not re.search(r'نسخه\s+اصل|اصل\s+نسخه', t[:gm.start()]):
        m = gm
    if m is None:
        om = ORIG_RE.match(t)
        if om:
            set_original(c, om.group('v'))
        else:
            classify_leading(c, t, hetero)
        return
    lead, phys = t[:m.start()].strip(' ؛'), t[m.end():]
    if lead:
        classify_leading(c, lead, hetero)
    parse_physical(c, phys)

# ---------------------------------------------------------------- note types (user's approval, 6 Aban 1405; plan section 10)

NOTE_RULES = [   # order = precedence of the main type; every other matching type goes to `also`
    ('contents', r'^\d+\s*[\.\-)]\s'),   # an item of a numbered list of texts in a collection
    ('cataloguer', r'^(?:در\s+فهرست|تذکر|مکرر|ضمیمه|ر\.\s*ک|نک\.|نیز\s+ن)|^\(\d+\)$|به\s+خطا|دانسته\s+شده'),
    ('acquisition', r'^(?:اهدایی|اهدائی|خریداری|انتقالی|واگذاری|امانی)|به\s+کتابخانه\s+\S+\s+(?:اهدا|واگذار)|به\s+کتابخانه(?:\s+\S+){0,3}\s+(?:رسید|آمد|داده)'),
    ('endowment', r'وقف|واقف|موقوف'),
    ('certificate', r'اجازه|سماع|قرائت|انهاء|انهای|بلاغ|بلغ\s'),
    ('ownership', r'تملک|از\s+آن\s+\S+(?:\s+\S+){0,2}\s+بوده|ملکیت|تملّک|مالک|در\s+نزد|اهدای\s+کتاب|اهدا\s+به|هدیه|ابتیاع|انتقال\s+به\s+ملک'),
    ('seal', r'مهر\s|مهری|مهرها|^مهر|سجع|«عبده|«الراجی|نقش\s+مهر|^«[^»]+»\s*\((?:مربع|بیضی|بیضوی|دایره|مدور|مستطیل|کتابی|لوزی)\)$'),
    ('collation', r'مقابله|تصحیح|مصحح|نسخه[‌ ]?بدل|«خ\s*ل»|کاستی|افتاده‌ها|بدل\s'),
    ('marginalia', r'حاشیه|حواشی|محشی|هامش|تعلیقه|تعلیقات|حاشیه‌نویسی'),
    ('transcription', r'مسوده|مسودّه|مبیضه|منشی|به\s+خط\s+(?!مؤلف)|از\s+روی|نقل\s+از|منقول\s+از|استنساخ|کاتب|کتابت|به\s+خواهش|به\s+جهت|به\s+دستور|نگارش\s+یافته|به\s+دست\s+چند'),
    ('diagram', r'اشکال|جداول|دایره|دوایر|نقشه|تشریح|هندسی|نجومی|زایچه|شکل\s|اسطرلاب'),
    ('illustration', r'نگاره|نقاشی|مصور|تصویر|تصاویر|مینیاتور|مجلس\s+(?:تصویر|نقاشی)|صورت\s+\S+\s+کشیده'),
    ('decoration', r'عناوین|سرنج|سرخی|شنگرفی|پیشانی|مذهب|سرلوح|کمند|ترنج|شنگرف|لاجورد|زرین|طلا|زر\s|زر$|کتیبه|مرصع|افشان|گل\s+و\s+بوته|مجدول|جدول|حل[‌ ]?کاری|تشعیر|شمسه'),
    ('codicology', r'قلم\s*خوردگی|خط\s*خوردگی|صفحه\s*شمار|شماره\s*گذاری|رکابه|عطف|لبه|صحافی|صحاف|آب[‌ ]?دیدگی|موریانه|وصالی|رطوبت|پارگی|کرم[‌ ]?خوردگی|آشفته|جابجا|نونویس|'
                   r'ستون|سطور|مورب|کیفیت\s+تصویر|بیاض|سفینه|کاغذ|اوراق|برگ‌ها|ورق‌ها|بی[‌ ]?نقطه|نقطه'),
    ('annex', r'(?:^|\s)(?:در|پشت|بر|روی)\s+(?:پایان|آخر|آغاز|ابتدا|اول|انتها|پشت|برگ|صفحه|جلد)|فوائد|فائده|فایده|یادداشت|'
              r'اضافه\s+دارد|افزوده|نوشته‌ای|صورت\s+(?:اجازه|وقفنامه|نامه)|سپس|همراه\s+است'),
    ('cataloguer', r'فهرست|تذکر|نام\s+(?:مؤلف|کتاب|کاتب)|به\s+قرینه|به\s+استناد|تعیین\s+شد|شناخته\s+نشد|ناشناخته|مجلدات|'
                   r'شماره\s+\d|غیر\s+از\s+رساله|با\s+نسخه\s+\S+\s+(?:یکی|مقایسه)'),
    ('contents', r'^کتب\s|^از\s.+\sتا\s|تا\s*(?:کتاب|پایان|آخر)|حدیث|تفسیر|قواعد|نامه|مطالب|^فی\s|پاسخ|شامل|مشتمل|دارای|اشعار|شعر|شاعر|قصیده|قصاید|غزل|مثنوی|رباعی|مراثی|مدایح|جنگ|منتخب|ترجمه|بیت|باب|فصل|'
                 r'رساله|در\s+(?:بیان|ذکر|شرح|فضیلت|احوال)|درباره|مقدمه'),
]
NOTE_RULES = [(t, re.compile(p)) for t, p in NOTE_RULES]
BY_AUTHOR = re.compile(r'(?:به\s+خط|از|توسط|خود|دست)\s+(?:خود\s+)?(?:مؤلف|مصنف|ناظم|شارح)|(?:حواشی|تصحیح|مقابله|اجازه|تعلیقات|'
                       r'تعلیقه|یادداشت)(?:\s+و\s+\S+)?\s+(?:از\s+)?(?:مؤلف|مصنف|ناظم|شارح)|شده[‌ ]?ی?\s+(?:مؤلف|مصنف)|(?:مؤلف|مصنف)$')
SEAL_SHAPE = re.compile(r'\((مربع|بیضی|بیضوی|دایره|دایره‌ای|مدور|گرد|مستطیل|کتابی|لوزی|هشت\s*ضلعی|شش\s*ضلعی|چهارگوش)\)|'
                        r'(?:مهر\s+)?(مربع|بیضی|بیضوی|مدور|مستطیل|کتابی|لوزی|هشت\s*ضلعی)(?:\s|$)')
HEDGE_ANY = re.compile(r'(?:^|\s)(گویا|ظاهراً|ظاهرا|احتمالاً|احتمالا|شاید|محتملاً)(?:\s|$)')


def classify_note(text: str) -> Dict[str, Any]:
    t = fa(text)
    hits = [typ for typ, rx in NOTE_RULES if rx.search(t)]
    if 'seal' in hits and re.search(r'^مهر\s+صحاف|مهر\s+صحاف', t):
        hits = ['seal'] + [h for h in hits if h != 'seal'] + ['codicology']        # binder's seal (ruling, 6 Aban)
    if re.search(r'زر|طلا|لاجورد|سرخ|تحریر|منقش|گل\s|نقاشی|زمینه|الوان|تذهیب', t):
        for h in ('diagram', 'marginalia'):
            if h in hits and 'decoration' in hits and hits.index(h) < hits.index('decoration'):
                hits.remove(h)
                hits.insert(hits.index('decoration') + 1, h)
    if 'illustration' in hits and 'diagram' in hits:
        hits.remove('illustration')            # scientific figures (anatomy, astronomy) are diagrams
    if 'certificate' in hits and re.search(r'صورت\s+اجازه|متن\s+اجازه', t):
        hits.remove('certificate')
        hits = ['annex'] + [h for h in hits if h != 'annex'] + ['certificate']   # an ijaza copied as a text
    main = hits[0] if hits else 'other'
    also = [h for h in dict.fromkeys(hits[1:]) if h != main]
    out: Dict[str, Any] = {'type': main, 'also': also, 'by_author': False, 'by_author_hedge': None,
                           'seal': None, 'hedge': None}
    hm = HEDGE_ANY.search(t)
    if hm:
        out['hedge'] = hm.group(1)
    if BY_AUTHOR.search(t) and (main in ('marginalia', 'collation', 'certificate', 'annex', 'transcription')
                                or set(also) & {'marginalia', 'collation', 'certificate'}):
        out['by_author'] = True
        out['by_author_hedge'] = out['hedge']
    if main == 'seal' or 'seal' in also:
        lm = re.search(r'«([^»]+)»', text)
        sm = SEAL_SHAPE.search(t)
        out['seal'] = {'legend': lm.group(1) if lm else None,
                       'shape': (sm.group(1) or sm.group(2)) if sm else None}
    return out


# ---------------------------------------------------------------- volume

def split_entries(lines: List[Line]) -> List[Tuple[str, List[Line]]]:
    entries: List[Tuple[str, List[Line]]] = []
    cur: List[Line] = []
    kind = None
    for l in lines:
        t = l.text
        is_work = t.startswith('●')
        is_ref = ('←' in t and not is_work and not t.startswith(('آغاز', 'انجام'))
                  and 'شماره نسخه' not in t and len(t) < 200)
        if is_work or is_ref:
            if cur and kind:
                entries.append((kind, cur))
            cur, kind = [l], ('work' if is_work else 'ref')
            if is_ref:
                entries.append((kind, cur))
                cur, kind = [], None
            continue
        if kind:
            cur.append(l)
    if cur and kind:
        entries.append((kind, cur))
    return entries


ORDINALS = {'اول': 1, 'نخست': 1, 'یکم': 1, 'دوم': 2, 'سوم': 3, 'سیم': 3, 'چهارم': 4, 'پنجم': 5, 'ششم': 6,
            'هفتم': 7, 'هشتم': 8, 'نهم': 9, 'دهم': 10, 'یازدهم': 11, 'دوازدهم': 12}


def part_key(label: str) -> Optional[Tuple[str, int]]:
    """«جلد ششم», «جلد 6», «ج6» → ('جلد', 6); None when the label names no numbered part."""
    m = re.match(r'^(جلد|ج|مجلد|دفتر|قسمت|بخش|ربع|مقاله|کتاب|فن|جزء|جزو)\s*(.*)$', fa(label.strip()))
    if not m:
        return None
    kind, rest = ('جلد' if m.group(1) in ('ج', 'مجلد') else 'جزء' if m.group(1) == 'جزو' else m.group(1)), m.group(2).strip()
    d = re.match(r'^(\d+)', rest)
    n = int(d.group(1)) if d else ORDINALS.get(rest.split()[0] if rest else '')
    return (kind, n) if n else None


def link_part_refs(w):
    """A copy whose incipit or explicit is «برابر جلد 6» points at the work's own part incipit/explicit, when listed."""
    for side in ('incipit', 'explicit'):
        index = {part_key(p['label']): i for i, p in enumerate(w[side + '_parts'], 1) if part_key(p['label'])}
        if not index:
            continue
        for c in w['copies']:
            rec = c.get(side)
            if rec and rec.get('same_as_ref'):
                i = index.get(part_key(rec['same_as_ref']))
                if i:
                    rec['same_as_part'] = i


def parse_work(lines: List[Line], vol: int, ordinal: int) -> Dict[str, Any]:
    # the first copy heading, not any line with «شماره نسخه» («… و شماره نسخه اصل در محل نگهداری آن …» in a
    # description, vol 24 «فهرس للمصورات»), which cut the description short and dropped the line (fahares step 14.141)
    first_copy = next((i for i, l in enumerate(lines) if i > 0 and 'شماره نسخه' in l.text and copy_head(l.text)), len(lines))
    w = parse_work_header(lines[:first_copy], vol, ordinal)
    hetero = w['heterogeneous'] is not None
    blocks: List[List[Line]] = []
    for l in lines[first_copy:]:
        if 'شماره نسخه' in l.text and copy_head(l.text):
            blocks.append([l])
        elif blocks:
            blocks[-1].append(l)
    copies: List[Dict[str, Any]] = []
    for b in blocks:
        c = parse_copy(b, len(copies) + 1, hetero)
        body = c['raw_text'].split('\n', 1)[1] if '\n' in c['raw_text'] else ''
        body_wo_cit, _ = take_trailing_citation(body)
        if copies and re.fullmatch(r'همان\s+نسخه(?:\s+بالا)?', body_wo_cit.strip(' .')):
            # same physical copy listed again from another catalogue: merge (ruling of section 7)
            copies[-1]['other_listings'].append({'city': c['city'], 'library': c['library'],
                                                 'shelfmark': c['shelfmark'],
                                                 'catalog_citation': c['catalog_citation'],
                                                 'line': c['provenance']['line_start']})
            continue
        if c['original_copy'] and c['original_copy']['kind'] == 'previous' and copies:
            c['original_copy']['previous_seq'] = copies[-1]['key']['seq'] or copies[-1]['key']['ordinal']
        c['key']['ordinal'] = len(copies) + 1
        copies.append(c)
    if w['provenance']:
        w['provenance']['line_end'] = lines[-1].no
        w['provenance']['page_end'] = lines[-1].page_end
    w['copies'] = copies
    link_part_refs(w)
    apply_compound_people(w)
    # the level of doubt beside every hedge word, from the table the site reads too (fahares step 14.773)
    return add_levels(w)


# Compound names, «الف و ب» or «الف و دیگران» (fahares backlog item 28, step 14.491). The reviewed decision for each
# name is kept in reconciliations/fankha_compound_people.json, so a new parse comes to the same people as the site:
# split → one entry per part; others → the named parts and the «و دیگران» flag; edit → the corrected name; keep,
# not_a_name and review → the name as printed. A name with no decision only loses a final «و دیگران» to the flag.
COMPOUND_FILE = os.path.join(ROOT, 'reconciliations', 'fankha_compound_people.json')
AND_OTHERS = re.compile(r'\s+و\s+(?:دیگران|ديگران|غیره|غيره|چند\s+کاتب\s+دیگر)\s*$')
_compound: Optional[Dict[str, Dict[str, Any]]] = None


def compound_key(name: str) -> str:
    name = PAGE.sub(' ', name).replace('ي', 'ی').replace('ك', 'ک').replace('\u200c', ' ')
    return re.sub(r'\s+', ' ', name).strip()


def compound_decision(name: str) -> Optional[Dict[str, Any]]:
    global _compound
    if _compound is None:
        with open(COMPOUND_FILE, encoding='utf-8') as fh:
            _compound = {compound_key(e['name']): e for e in json.load(fh)['entries']}
    return _compound.get(compound_key(name))


def compound_people(name: str) -> Tuple[List[Dict[str, Any]], bool]:
    """The people a printed name stands for, each {name, note, text_only, compound}, and the «و دیگران» flag."""
    e = compound_decision(name)
    if e and e['decision'] in ('split', 'others') and e['parts']:
        return ([{'name': p['name'], 'note': p.get('note'), 'text_only': bool(p.get('text')), 'compound': name}
                 for p in e['parts']], e['decision'] == 'others' or bool(e.get('has_others')))
    if e and e['decision'] == 'edit' and (e.get('person_set') or {}).get('name'):
        return [{'name': e['person_set']['name'], 'note': None, 'text_only': False, 'compound': name}], False
    if e:
        return [{'name': name, 'note': None, 'text_only': False, 'compound': None}], False
    m = AND_OTHERS.search(name)
    if m and name[:m.start()].strip():
        return [{'name': name[:m.start()].strip(), 'note': None, 'text_only': False, 'compound': name}], True
    return [{'name': name, 'note': None, 'text_only': False, 'compound': None}], False


def apply_compound_people(w):
    a = w.get('author')
    w['authors'], w['authors_and_others'] = (compound_people(a['name']) if a and a.get('name') else ([], False))
    for c in w['copies']:
        scribes, others = [], False
        for s in c['scribes']:
            people, more = compound_people(s['name'])
            others = others or more
            for p in people:
                scribes.append({**s, 'name': p['name'], 'note': p['note'] or s.get('note'), 'text_only': p['text_only'],
                                'compound': p['compound']})
        c['scribes'], c['scribes_and_others'] = scribes, others


def parse_volume(vol: int, text: str) -> Dict[str, Any]:
    lines = prepare(text)
    works, refs = [], []
    for kind, ls in split_entries(lines):
        if kind == 'ref':
            src, _, tgt = ls[0].text.partition('←')
            refs.append({'source': src.strip(), 'target': tgt.strip(), 'vol': vol,
                         'page': ls[0].page_start, 'line': ls[0].no})
        else:
            works.append(parse_work(ls, vol, len(works) + 1))
    return {'works': works, 'referrals': refs}


def text_commit() -> Optional[str]:
    try:
        return subprocess.check_output(['git', '-C', ROOT, 'log', '-1', '--format=%H', '--', 'text/fankha'],
                                       text=True).strip() or None
    except Exception:
        return None


def main(argv: List[str]):
    vols = [int(a) for a in argv] or list(range(1, 35))
    out_dir = os.path.join(ROOT, 'json', 'fankha_v2')
    os.makedirs(out_dir, exist_ok=True)
    commit = text_commit()
    for v in vols:
        with open(os.path.join(ROOT, 'text', 'fankha', f'fankha_vol_{v:02d}.txt'), encoding='utf-8') as fh:
            data = parse_volume(v, fh.read())
        doc = {'schema': 'fankha/v2', 'parser_version': PARSER_VERSION, 'text_commit': commit, 'volume': v,
               'total_works': len(data['works']),
               'total_copies': sum(len(w['copies']) for w in data['works']), **data}
        with open(os.path.join(out_dir, f'fankha_vol_{v:02d}.json'), 'w', encoding='utf-8') as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=1)
        print(f'vol {v:2d}: {doc["total_works"]} works, {doc["total_copies"]} copies')


if __name__ == '__main__':
    main(sys.argv[1:])
