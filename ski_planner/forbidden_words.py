"""The words that no text of ours may have: no text calls a place safe.

One list for all of the app (Design Doc, section 4.1.3, rule 6). It refuses too
much rather than too little. The rating of a center is data and not a text of
ours: it stands in its own field with its credit, and this check does not read a
whole JSON document but one text at a time.

It holds all that the summary (summary_rules.py) and the list of places
(places.py) refuse. A test compares them.
"""

import re
import unicodedata

# Between two words of one sentence.
_GAP = r"[ ,'-]+"
_FEW_WORDS = rf"(?:\w+{_GAP}){{0,3}}?"
_NOT = r"(?:not|\w+n't|cannot|never|no longer|hardly|nothing|nor)"
_PERIL = r"(?:risks?|dangers?|hazards?)"
_LITTLE = r"(?:no|zero|without|low|lower|little|minimal|small|slight|negligible|free of|free from)"
_IS_LITTLE = r"(?:low|lower|little|minimal|small|slight|negligible|limited|gone|none|zero|absent)"

_REFUSED = re.compile(
    r"\b(?:"
    + "|".join(
        (
            r"(?:un)?safe\w*",
            r"secure\w*|harmless|stable|riskless",
            rf"(?:avalanche|worry|{_PERIL})\W?free",
            r"all[- ]clear|green light|good to go|go for it|go ahead",
            r"(?:ok|okay|fine|good) to (?:go|ski|ride)",
            # Any sign can stand between these words, as in "no/danger".
            rf"{_LITTLE}\W+(?:\w+\W+)?{_PERIL}",
            rf"{_PERIL}{_GAP}{_FEW_WORDS}{_IS_LITTLE}",
            rf"{_NOT}{_GAP}{_FEW_WORDS}(?:dangerous|hazardous|risky)",
            rf"(?:{_NOT}|no|without){_GAP}{_FEW_WORDS}(?:worry|worries|fear|concerns?|concerned)",
            r"no avalanches",
            rf"avalanches?{_GAP}{_FEW_WORDS}(?:unlikely|impossible)",
            rf"(?:{_NOT}|can not){_GAP}{_FEW_WORDS}avalanche",
        )
    )
    + r")\b"
)


def refused(text: str) -> list[str]:
    """The parts of the text that no page and no summary may have."""
    plain = unicodedata.normalize("NFKC", text).replace("\u2019", "'")
    plain = "".join(c for c in plain if unicodedata.category(c) != "Cf")
    plain = re.sub(r"\s+", " ", plain).lower()
    # The text as it is counts too: a sign that nobody sees can split two words.
    return _REFUSED.findall(plain) or _REFUSED.findall(text.lower())
