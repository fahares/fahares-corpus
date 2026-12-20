"""The level of doubt beside each hedge word (fahares backlog item 18, step 14.773).
Run: python3 -m unittest tests.test_certainty"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

import certainty as C  # noqa: E402
import fankha_parser_v2 as P  # noqa: E402


def copy(text):
    """The physical line of a copy, with the levels the parser adds to a work"""
    c = P.new_copy()
    P.parse_physical(c, text)
    return C.add_levels(c)


class CertaintyTest(unittest.TestCase):
    def test_the_level_of_each_word(self):
        self.assertEqual(C.level('شاید'), 'doubtful')
        self.assertEqual(C.level('(؟)'), 'doubtful')
        self.assertEqual(C.level('محتملا'), 'probable')      # without the tanwin
        self.assertEqual(C.level('منسوب به'), 'probable')
        self.assertEqual(C.level('حدودا'), 'probable')        # a word the table does not know
        self.assertIsNone(C.level(None))
        self.assertIsNone(C.level(' '))

    def test_a_hedge_glued_to_a_date_is_split_off(self):
        c = copy('خط: نسخ، بی‌کا، تا: محتملاًقرن12؛ 120گ')
        self.assertEqual((c['copy_date']['raw'], c['copy_date']['hedge'], c['copy_date']['certainty']), ('قرن12', 'محتملاً', 'probable'))
        c = copy('خط: نسخ، بی‌کا، تا: 1050ق؛ 120گ')
        self.assertIsNone(c['copy_date']['certainty'])

    def test_a_question_mark_after_a_scribes_name_is_a_reading_and_stays(self):
        c = copy('خط: نسخ، کا: علی بن حسن المحرر (؟)، تا: 1050ق؛ 10گ')
        self.assertEqual((c['scribes'][0]['name'], c['scribes'][0]['hedge']), ('علی بن حسن المحرر (؟)', None))
        c = copy('خط: نسخ، کا: گویا علی بن حسن، تا: 1050ق؛ 10گ')
        self.assertEqual((c['scribes'][0]['name'], c['scribes'][0]['certainty']), ('علی بن حسن', 'probable'))
        c = copy('خط: نسخ، کا: علی بن حسن (گویا)، تا: 1050ق؛ 10گ')
        self.assertEqual((c['scribes'][0]['name'], c['scribes'][0]['hedge'], c['scribes'][0]['certainty']), ('علی بن حسن', 'گویا', 'probable'))

    def test_a_place_with_a_question_mark_is_doubtful(self):
        c = copy('خط: نسخ، بی‌کا، جا: اصفهان (؟)، تا: 1050ق؛ 10گ')
        self.assertEqual((c['copy_place']['v'], c['copy_place']['certainty']), ('اصفهان', 'doubtful'))


if __name__ == '__main__':
    unittest.main()
