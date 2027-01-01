"""The words that no text of ours may have: no text calls a place safe.

Two lists (Design Doc, section 4.1.3, rule 6). `refused` is for each text of the
app. `refused_in_backcountry` has more, for the texts on backcountry places: there,
"conditions are good" says too much. They refuse too much rather than too little. The rating of a center is data and not a text of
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

# "Do not go near avalanche terrain" tells people to stay away. Only this command,
# at the start of a sentence: "this route does not go near avalanche terrain" says
# that a place has no danger. The rest of the sentence is still read.
_STAY_AWAY = re.compile(r"(^\s*|[.!?]\s+)do not go (?:near|in|into|on|under|below) ")


def _one_of(*parts: str) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(parts) + r")\b")


_REFUSED = _one_of(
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
    rf"avalanches?{_GAP}{_FEW_WORDS}(?:unlikely|impossible|rare|uncommon)",
    r"(?<!not )(?<!never )trust (?:this|that|the|these) (?:slopes?|snow\w*|terrain|bowl|face)",
    rf"(?:{_NOT}|can not){_GAP}(?!{_CANNOT_TELL}){_FEW_WORDS}avalanche",
    rf"(?:{_NOT}|unlikely|impossible){_GAP}{_FEW_WORDS}(?:slide|slides|sliding|slid|release)",
    rf"{_LITTLE}\W+(?:\w+\W+)?{_CHANCE}{_GAP}{_FEW_WORDS}{_SLIDE}",
    rf"{_CHANCE}{_GAP}{_FEW_WORDS}{_SLIDE}{_GAP}{_FEW_WORDS}{_IS_LITTLE}",
    rf"{_SLIDE}{_GAP}{_CHANCE}{_GAP}{_FEW_WORDS}{_IS_LITTLE}",
)

_REFUSED_IN_BACKCOUNTRY = _one_of(
    r"good (?:choice|option|pick|bet|idea|place|spot|day) (?:today|for|to)",
    r"good (?:choice|option|pick|bet)",
    rf"best{_GAP}(?:\w+{_GAP}){{0,2}}?(?:place|spot|choice|pick|bet|option)s?",
    rf"conditions?{_GAP}{_FEW_WORDS}{_IS_GOOD}",
    r"(?:well|fully|completely)[ -]protected",
    r"(?:solid|strong|good|settled|well[ -]bonded|healthy|firm)[ -]snow ?pack",
    rf"snow ?pack{_GAP}{_FEW_WORDS}(?:{_IS_GOOD}|settled|well[ -]bonded|healthy|firm)",
    r"no problems?",
    r"sheltered from",
    r"(?:well|strongly|firmly)[ -]bonded",
)


def refused_in_backcountry(text: str) -> list[str]:
    """The parts that a text on a backcountry place may not have. It holds all
    that `refused` holds."""
    return _find(text, _REFUSED, _REFUSED_IN_BACKCOUNTRY)


def refused(text: str) -> list[str]:
    """The parts of the text that no page and no summary may have."""
    return _find(text, _REFUSED)


def _find(text: str, *lists: re.Pattern) -> list[str]:
    """What the lists find in the text.

    Our texts are English. After the accents are gone, each letter that is not
    a to z is refused, because it can look like one: a Cyrillic "a" in "safe".
    """
    plain = unicodedata.normalize("NFKD", text).replace("\u2019", "'")
    plain = "".join(c for c in plain if unicodedata.category(c) not in ("Cf", "Mn"))
    plain = re.sub(r"\s+", " ", plain).lower()
    if strange := [c for c in plain if c.isalpha() and not c.isascii()]:
        return strange
    # The text as it is counts too: a sign that nobody sees can split two words.
    plain, as_it_is = (_STAY_AWAY.sub(r"\1keep out of ", x) for x in (plain, text.lower()))
    return [x for found in lists for x in found.findall(plain) or found.findall(as_it_is)]
