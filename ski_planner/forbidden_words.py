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
_CHANCE = r"(?:likelihood|chances?|probability|odds|potential|possibility)"
_SLIDE = r"(?:avalanch\w*|slid\w*|releas\w*)"
_IS_GOOD = r"(?:fine|good|great|ok|okay|perfect|excellent|ideal|benign|favou?rable|solid|strong)"
# "We cannot tell the avalanche danger" is a warning that the app needs. It says
# what we do not know, so it is not "there is no avalanche danger".
_CANNOT_TELL = (
    r"(?:tell|know|say|read|show|judge|predict)[ ]"
    r"(?:the|today's|how|what|where|when|if|whether)\b"
)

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
            rf"(?:{_NOT}|can not){_GAP}(?!{_CANNOT_TELL}){_FEW_WORDS}avalanche",
            rf"(?:{_NOT}|unlikely|impossible){_GAP}{_FEW_WORDS}(?:slide|slides|sliding|slid|release)",
            rf"{_LITTLE}\W+(?:\w+\W+)?{_CHANCE}{_GAP}{_FEW_WORDS}{_SLIDE}",
            rf"{_CHANCE}{_GAP}{_FEW_WORDS}{_SLIDE}{_GAP}{_FEW_WORDS}{_IS_LITTLE}",
            rf"{_SLIDE}{_GAP}{_CHANCE}{_GAP}{_FEW_WORDS}{_IS_LITTLE}",
            rf"best{_GAP}(?:\w+{_GAP}){{0,2}}?(?:place|spot|choice|pick|bet|option)s?",
            rf"conditions?{_GAP}{_FEW_WORDS}{_IS_GOOD}",
            r"(?:well|fully|completely)[ -]protected",
            r"(?:solid|strong|good|settled|well[ -]bonded|healthy|firm)[ -]snow ?pack",
            rf"snow ?pack{_GAP}{_FEW_WORDS}(?:{_IS_GOOD}|settled|well[ -]bonded|healthy|firm)",
        )
    )
    + r")\b"
)


def refused(text: str) -> list[str]:
    """The parts of the text that no page and no summary may have.

    Our texts are English. After the accents are gone, each letter that is not
    a to z is refused, because it can look like one: a Cyrillic "a" in "safe".
    """
    plain = unicodedata.normalize("NFKD", text).replace("\u2019", "'")
    plain = "".join(c for c in plain if unicodedata.category(c) not in ("Cf", "Mn"))
    plain = re.sub(r"\s+", " ", plain).lower()
    if strange := [c for c in plain if c.isalpha() and not c.isascii()]:
        return strange
    # The text as it is counts too: a sign that nobody sees can split two words.
    return _REFUSED.findall(plain) or _REFUSED.findall(text.lower())
