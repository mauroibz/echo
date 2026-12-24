"""How a name sounds to a Spanish ear (stdlib only), to recognize it behind other spellings.

A speech model that does not know a name writes something that sounds like it, and something else
each time, in whatever language the sound suggests. The key folds what Spanish pronounces alike
(b and v, s and z, ll and y, a silent h, "hui", "güi" and an English "wi"), and the distance counts
how many sounds differ, a vowel for another vowel as less than half a sound.
"""

from __future__ import annotations

import re
import unicodedata
from functools import cache

_RULES = [(re.compile(a), b) for a, b in (
    (r"ph", "f"), (r"sh", "s"), (r"ch", "č"), (r"qu(?=[ei])", "k"),
    (r"^w[ae]?[iy]", "wi"),  # Wei-, Way-, Wi-: how English writes "hui"
    (r"^gu?(?=[uw][aeiouy])", ""), (r"^gu(?=[aeiy])", "w"), (r"^h?u(?=[aeiy])", "w"), (r"hu(?=[aeiy])", "w"),
    (r"gu(?=[ei])", "g"),
    (r"(?<=^wi)ll", "l"), (r"ll", "y"), (r"v", "b"), (r"c(?=[eiy])", "s"), (r"[cq]", "k"), (r"z", "s"),
    (r"g(?=[eiy])", "j"), (r"h", ""), (r"x", "ks"), (r"y(?![aeiou])", "i"), (r"ei", "e"), (r"m$", "n"))]
_VOWELS = frozenset("aeiou")
_VOWEL = 0.4  # one vowel for another
_EXTRA = 0.8  # a sound too many or too few


@cache
def key(word: str) -> str:
    """The word as a string of sounds."""
    w = "".join(c for c in unicodedata.normalize("NFD", word.casefold())
                if not unicodedata.combining(c) or c == "\u0303")
    w = unicodedata.normalize("NFC", w)
    for pattern, sound in _RULES:
        w = pattern.sub(sound, w)
    return re.sub(r"(.)\1", r"\1", w)


def distance(a: str, b: str) -> float:
    """How differently two words sound: 0 the same, 1 nothing in common."""
    a, b = key(a), key(b)
    if not a or not b:
        return 1.0
    row = [j * _EXTRA for j in range(len(b) + 1)]
    for i, x in enumerate(a, 1):
        new = [i * _EXTRA]
        for j, y in enumerate(b, 1):
            swap = 0.0 if x == y else _VOWEL if x in _VOWELS and y in _VOWELS else 1.0
            new.append(min(row[j - 1] + swap, row[j] + _EXTRA, new[-1] + _EXTRA))
        row = new
    return row[-1] / max(len(a), len(b))
