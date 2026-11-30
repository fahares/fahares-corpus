#!/usr/bin/env python3
"""Fankha's general references, apart from its library catalogues (fahares backlog item 41).

Usage:
  fankha_general_references.py           list the rows as they would be written
  fankha_general_references.py --write   rewrite catalogs/fankha_catalogs_parsed.json and the full table in
                                         catalogs/fankha_complete_catalogs_table.md

Fankha's list of sources (vol. 1, «منابع و مآخذ») ends with a part headed «برخی از مآخذ عمومی» (some general
references, PDF p. 94): al-A'lam, Brockelmann, Sezgin, al-Dhari'a, Rayhanat al-adab, Kashf al-zunun, Mu'jam
al-mu'allifin and others. It follows the last library of Yazd (row 608, محمود علومی), and the first extraction carried
the city «یزد» over to all of its 139 rows (609-747), took the first volume's text as the library of the rest
(«الذریعه الی تصانیف الشیعه الجزء االول(» for all 28 volumes) and found no catalogers.

Every row gets `entry_type` (`library_catalogue`, or `general_reference` for these) and `section`. A reference has
no city and no library; its work, its authors (in `authors`, not `catalogers`: they wrote a book about books, not a
catalogue of a library), its volume, publisher, year and pages come from the print. Each work's title and authors are
written here once, from the print; the volume, year and pages are read from each row's `raw_entry`.
"""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JSON = ROOT / 'catalogs' / 'fankha_catalogs_parsed.json'
TABLE = ROOT / 'catalogs' / 'fankha_complete_catalogs_table.md'
FIRST, LAST = 609, 747
SECTION = 'برخی از مآخذ عمومی'

# (first row, last row, the work's title, its authors, its publisher)
WORKS = [
    (609, 616, 'الأعلام: قاموس تراجم لأشهر الرجال و النساء من العرب و المستعربین و المستشرقین', ['خیر الدین الزرکلی'], 'دار العلم للملایین، بیروت'),
    (617, 617, 'احوال و آثار خواجه نصیرالدین طوسی', ['محمدتقی مدرس رضوی'], 'انتشارات اساطیر'),
    (618, 619, 'ایضاح المکنون فی الذیل علی کشف الظنون عن اسامی الکتب و الفنون', ['اسماعیل پاشا البغدادی'], 'دار إحیاء التراث العربی، بیروت'),
    (620, 629, 'تاریخ الادب العربی', ['کارل بروکلمان'], 'الهیئة المصریة العامة للکتاب'),
    (630, 633, 'تاریخ نگارش‌های عربی', ['فؤاد سزگین'], 'مؤسسۀ نشر فهرستگان، خانۀ کتاب'),
    (634, 661, 'الذریعة الی تصانیف الشیعة', ['آقابزرگ طهرانی'], 'دار الأضواء، بیروت'),
    (662, 669, 'ریحانة الادب فی تراجم المعروفین بالکنیة او اللقب', ['محمدعلی مدرس تبریزی'], 'انتشارات خیام'),
    (670, 674, 'فهرست کتاب‌های چاپی فارسی', ['خانبابا مشار'], 'مؤلف، تهران'),
    (675, 681, 'فهرستگان نسخه‌های خطی حدیث و علوم حدیث شیعه', ['علی صدرائی خوئی'], 'سازمان چاپ و نشر دارالحدیث، قم'),
    (682, 688, 'فهرست نسخه‌های خطی فارسی', ['احمد منزوی'], 'مؤسسۀ فرهنگی منطقه‌ای، تهران'),
    (689, 698, 'فهرستوارۀ کتاب‌های فارسی', ['احمد منزوی'], 'انجمن آثار و مفاخر فرهنگی؛ مرکز دائرة‌المعارف بزرگ اسلامی'),
    (699, 699, 'فهرست‌های خودنوشت فیض کاشانی', ['محسن ناجی نصرآبادی'], 'بنیاد پژوهش‌های اسلامی'),
    (700, 700, 'فهرستوارۀ نسخه‌های خطی آثار علمی فیض کاشانی در گنجینۀ جهانی مخطوطات اسلامی', ['سید محمود مرعشی نجفی', 'محمدحسین امینی'], 'کتابخانۀ آیت‌الله مرعشی نجفی'),
    (701, 701, 'فهرست نسخه‌های مصنفات ابن سینا', ['یحیی مهدوی'], 'انتشارات دانشگاه تهران، تهران'),
    (702, 702, 'کتابشناسی فیض کاشانی', ['محسن ناجی نصرآبادی'], 'بنیاد پژوهش‌های اسلامی و مدرسۀ عالی شهید مطهری'),
    (703, 703, 'کتابشناسی جامع ملاصدرا', ['ناهید باقری خرمدشتی', 'فاطمه عسگری'], 'بنیاد حکمت اسلامی صدرا و کتابخانۀ ملی جمهوری اسلامی ایران'),
    (704, 704, 'کتابشناسی شیخ بهائی', ['سید محسن ناجی نصرآبادی'], 'مؤسسۀ چاپ و انتشارات آستان قدس رضوی'),
    (705, 705, 'کتابشناسی توصیفی فارابی', ['جعفر آقایانی چاوشی'], 'انتشارات هرمس'),
    (706, 706, 'کشف الحجب و الاستار عن اسماء الکتب و الاسفار', ['اعجاز حسین النیسابوری الکنتوری'], 'مکتبة آیة الله العظمی المرعشی النجفی، قم'),
    (707, 708, 'کشف الظنون عن اسامی الکتب و الفنون', ['حاجی خلیفه'], 'دار إحیاء التراث العربی، بیروت'),
    (709, 711, 'مؤلفات الزیدیة', ['سید احمد حسینی اشکوری'], 'مکتبة آیة الله العظمی المرعشی النجفی، قم'),
    (712, 712, 'مؤلفات الغزالی', ['عبدالرحمن بدوی'], 'وکالة المطبوعات'),
    (713, 717, 'معجم التراث الکلامی', ['اللجنة العلمیة فی مؤسسة الإمام الصادق (ع)', 'جعفر السبحانی'], 'مؤسسة الإمام الصادق (ع)، قم'),
    (718, 733, 'معجم المؤلفین: تراجم مصنفی الکتب العربیة', ['عمر رضا کحالة'], 'دار إحیاء التراث العربی، بیروت'),
    (734, 738, 'المعجم الشامل للتراث العربی المطبوع', ['محمد عیسی صالحیة'], 'معهد المخطوطات العربیة، القاهرة'),
    (739, 740, 'معجم المطبوعات العربیة و المعربة', ['یوسف الیان سرکیس'], 'مطبعة سرکیس بمصر'),
    (741, 745, 'معجم المخطوطات المطبوعة', ['صلاح الدین المنجد'], 'دار الکتاب الجدید، بیروت'),
    (746, 747, 'هدیة العارفین: اسماء المؤلفین و آثار المصنفین', ['اسماعیل پاشا البغدادی'], 'دار إحیاء التراث العربی، بیروت'),
]
# a volume whose author differs from the rest of its work's
AUTHORS = {737: ['محمد احمد المعصرانی']}

VOLUME = re.compile(r'(?:(?:القسم|(?:ال)?جزء)\s+\S+(?:\s+(?:و\s+)?\S+)?\s+من\s+)?(?:القسم|(?:ال)?مجلد|(?:ال)?جزء|جلد)\s*'
                    r'(?:[^\s،()\d]+)(?:\s+(?:و\s+)?(?:ال)?(?:عشرون|عشر))?')
YEAR = re.compile(r'(?<!\d)(1[34]\d\d|19\d\d|20[0-2]\d)(?!\d)')


def clean(s: str) -> str:
    """The PDF's lost «لا» ligature («االول» for «الاول») and its stray replacement characters."""
    return re.sub(r'\s+', ' ', s.replace('�', '').replace('اال', 'الا')).strip()


def volume(raw: str) -> str:
    m = VOLUME.search(re.sub(r'(مجلد|جلد|جزء)ال', r'\1 ال', clean(raw)))
    return m.group(0).strip() if m else ''


def year_and_pages(raw: str) -> tuple[str, str]:
    """The year and the pages: «صفحات 1473-2860», or a number glued to «ص» («336،ص»); where the print's two numbers
    stand together («1472 ،1350ص», read right to left: 1350, 1472 pages), the year is the one a year can be."""
    # a span of years or of book numbers («(1954-1960)», «(ش کتاب 847-1388)») is neither
    raw = re.sub(r'(?<!صفحات )(?<!صفحات)(?<!\d)\d{3,4}\s*-\s*\d{4}(?!\d)', ' ', clean(raw))
    pages = year = ''
    if m := re.search(r'صفحات\s*(\d+\s*-\s*\d+)', raw):
        pages = re.sub(r'\s', '', m.group(1))
    elif m := re.search(r'(\d+)\s*،\s*(\d+)\s*،?\s*:?\s*ص', raw):
        a, b = m.group(1), m.group(2)
        if YEAR.fullmatch(a) and not YEAR.fullmatch(b):
            year, pages = a, b
        else:
            year, pages = b, a
    elif m := re.search(r'(\d+)\s*،?\s*:?\s*ص(?![ا-ی])', raw):
        pages = m.group(1)
    if not year:
        years = [y for y in YEAR.findall(raw) if y != pages and y not in pages.split('-')]
        year = years[0] if years else ''
    return year, pages


def reference(row: dict) -> dict:
    first, last, title, authors, publisher = next(w for w in WORKS if w[0] <= row['id'] <= w[1])
    year, pages = year_and_pages(row['raw_entry'])
    return {
        'id': row['id'],
        'entry_type': 'general_reference',
        'section': SECTION,
        'city': '',
        'library': '',
        'catalog_title': title,
        'volume': volume(row['raw_entry']) if last > first else '',
        'catalogers': [],
        'authors': AUTHORS.get(row['id'], authors),
        'year': year,
        'pages': pages,
        'publisher': publisher,
        'raw_entry': row['raw_entry'],
    }


def rows() -> list[dict]:
    out = []
    for row in json.loads(JSON.read_text(encoding='utf-8')):
        if FIRST <= row['id'] <= LAST:
            out.append(reference(row))
        else:
            out.append({**{k: v for k, v in row.items() if k not in ('entry_type', 'section')},
                        'entry_type': 'library_catalogue', 'section': 'فهارس کتابخانه‌ها'})
    return out


def table_line(r: dict) -> str:
    title = r['catalog_title'] + (f" - {r['volume']}" if r['volume'] else '')
    cells = [str(r['id']), '—', 'مأخذ عمومی', title, '، '.join(r['authors']) or '-', r['year'] or '-', r['pages'] or '-',
             r['publisher'] or '-', r['raw_entry'].replace('|', '/')]
    return '| ' + ' | '.join(cells) + ' |'


def write_table(refs: list[dict]) -> None:
    by_id = {r['id']: r for r in refs}
    lines = TABLE.read_text(encoding='utf-8').split('\n')
    for i, line in enumerate(lines):
        m = re.match(r'\| (\d+) \| ', line)
        if m and int(m.group(1)) in by_id and line.count(' | ') >= 8:
            lines[i] = table_line(by_id[int(m.group(1))])
    TABLE.write_text('\n'.join(lines), encoding='utf-8')


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--write', action='store_true')
    args = p.parse_args()
    out = rows()
    refs = [r for r in out if r['entry_type'] == 'general_reference']
    if args.write:
        JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        write_table(refs)
        print(f'{len(refs)} general references written; {len(out) - len(refs)} library catalogues')
    else:
        for r in refs:
            print(r['id'], r['catalog_title'][:30], '|', r['volume'], '|', '، '.join(r['authors']), '|', r['year'], '|', r['pages'])


if __name__ == '__main__':
    main()
