"""The level of doubt of a cataloguer's hedge word (fahares backlog item 18, step 14.773).

One table for every parser: scripts/certainty_words.json, the same as App\\Support\\Certainty::WORDS on the site. A
hedge word gives «probable» or «doubtful»; none gives None (the value is given without doubt); a word the table does
not know is «probable», as on the site. A doubt about the reading of one word («(الحسین؟)») is no hedge and stays in
the value; an estimate («قرن 12», «در عصر مؤلف») is a range or a note, not a hedge.
"""
import json
import os
import re
from typing import Any, Optional

_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'certainty_words.json')
WORDS = json.load(open(_FILE, encoding='utf-8'))['words']


def _norm(s: str) -> str:
    """Without tanwin and other marks, with one kind of space and the Persian «ی» and «ک»."""
    s = re.sub(r'[ً-ْٰ]', '', s)
    s = s.replace('‌', ' ').replace('ي', 'ی').replace('ى', 'ی').replace('ك', 'ک').replace('?', '؟')
    return re.sub(r'\s+', ' ', s).strip()


_NORMALIZED = {_norm(w): level for w, level in WORDS.items()}


def level(hedge: Optional[str]) -> Optional[str]:
    """The level a hedge says: «probable», «doubtful», or None for no hedge."""
    hedge = (hedge or '').strip().strip('()').strip()
    if not hedge:
        return None
    return WORDS.get(hedge) or _NORMALIZED.get(_norm(hedge)) or 'probable'


def add_levels(node: Any) -> Any:
    """Puts «certainty» beside every «hedge» of a parsed record («autograph_certainty» beside «autograph_hedge»), in place,
    and returns the record."""
    if isinstance(node, dict):
        # «hedge» beside a value, and «autograph_hedge», «by_author_hedge» beside a flag; not the qualifier of a
        # heterogeneous copy, which says its own level
        for key in [k for k in node if k == 'hedge' or k.endswith('_hedge')]:
            if key == 'hedge' and 'qualifier' in node:
                continue
            node[key[:-len('hedge')] + 'certainty'] = level(node[key])
        for v in list(node.values()):
            add_levels(v)
    elif isinstance(node, list):
        for v in node:
            add_levels(v)
    return node
