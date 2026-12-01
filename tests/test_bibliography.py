"""Fankha's work bibliographies read into {source, volume, page, note} (fahares backlog item 42).

Run: python3 -m unittest discover tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from fankha_bibliography import load_names, read

PATTERN, KEYS, VOLUMES = load_names()


def cites(text):
    return [{k: v for k, v in c.items() if v is not None} for c in read(text, PATTERN, KEYS, VOLUMES)]


class ReadTest(unittest.TestCase):
    def test_one_citation_in_fankhas_order(self):
        self.assertEqual(cites('الذریعة 243/6'), [{'source': 'dharia', 'name': 'الذریعة', 'volume': 6, 'page': 243}])

    def test_spellings_of_one_source(self):
        for text in ['الذريعه 243/6', 'ذریعه 243/6', 'الذریعة الی تصانیف الشیعة 243/6']:
            self.assertEqual(cites(text)[0]['source'], 'dharia', text)
        for text in ['حاجی خلیفه 1882/2', 'چلبی 51/2', 'کشف الظنون، حاجی خلیفه 473/1']:
            self.assertEqual(cites(text)[0]['source'], 'kashf', text)

    def test_citations_joined_by_a_comma(self):
        self.assertEqual([(c['source'], c.get('volume'), c['page']) for c in cites('دنا 581/2, فهرستواره منزوی 159/7')],
                         [('dena', 2, 581), ('monzavi', 7, 159)])
        # an unknown source before a known one
        self.assertEqual([(c.get('source'), c['name']) for c in cites('اثر آفرینان 349/4، فهرستواره منزوی 168/1')],
                         [(None, 'اثر آفرینان'), ('monzavi', 'فهرستواره منزوی')])

    def test_bare_page_continues_the_volume_before_it(self):
        self.assertEqual([(c['volume'], c['page']) for c in cites('الذریعة 130/24 و 131')], [(24, 130), (24, 131)])
        # bare citations that split_bib_citations joined to the one before them
        self.assertEqual([(c['volume'], c['page']) for c in cites('الذریعة 865/9؛ 221/2؛ 287/26')],
                         [(9, 865), (2, 221), (26, 287)])

    def test_volume_first(self):
        self.assertEqual(cites('دنا، ج4، ص692-694 (76 نسخه)'),
                         [{'source': 'dena', 'name': 'دنا', 'volume': 4, 'page': 692, 'page_end': 694, 'note': '(76 نسخه)'}])
        self.assertEqual([(c['volume'], c['page']) for c in cites('الاوقاف العامة موصل 4: 15')], [(4, 15)])
        # «1/55» against Fankha's order: 55 is no volume of al-Dhari'a
        self.assertEqual([(c['volume'], c['page']) for c in cites('الذریعه: 1/55')], [(1, 55)])

    def test_prose_is_the_note(self):
        self.assertEqual(cites('سرکیس 1291/2 که هیچیک از این کار او نام نبرده‌اند'),
                         [{'source': 'sarkis', 'name': 'سرکیس', 'volume': 2, 'page': 1291,
                           'note': 'که هیچیک از این کار او نام نبرده‌اند'}])

    def test_numbers_that_are_no_place(self):
        self.assertEqual([c['page'] for c in cites('دنا 1102/1 (8 نسخه)')], [1102])
        self.assertEqual([(c.get('volume'), c['page']) for c in cites('فهرست مشایخ 286، ش 129 «رساله»')], [(None, 286)])

    def test_one_volume_book(self):
        self.assertEqual(cites('فرهنگ سخنوران 513'), [{'source': 'sokhanvaran', 'name': 'فرهنگ سخنوران', 'volume': 1, 'page': 513}])

    def test_name_only_where_a_citation_begins(self):
        # «ریو» inside «بریو» and «دنا» inside a word are no citations
        self.assertNotIn('rieu', [c.get('source') for c in cites('بریو 12')])
        self.assertEqual([c.get('source') for c in cites('سیدنا 12')], [None])

    def test_longest_name_wins(self):
        self.assertEqual(cites('بروکلمان ذیل 500/1')[0]['source'], 'brockelmann-suppl')
        self.assertEqual(cites('فهرست مشترک پاکستان 1023/2')[0]['source'], 'mushtarak-pakistan')


if __name__ == '__main__':
    unittest.main()
