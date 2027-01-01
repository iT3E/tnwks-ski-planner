"""The published forecast of a center, from the answers of its feed (rules 2,
5 and 7). Pure functions: center_feed.py makes the requests.

Only what a level needs is copied: the ratings, the times, the zone, the name of
the center and the link. The name of the forecaster, the texts and the travel
advice are never copied.

A rating has no date in the feed, only "current" or "tomorrow". Only "current"
is read, and it counts for one ski day: the first one that starts after the issue
time. A forecast with a late end time says nothing on a second day.

An answer that nobody can read gives no level. When it may hold a High, that
High is kept: see possible_high in center_feed.py.
"""

import re
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from ski_planner.backcountry import shared
from ski_planner.backcountry.danger import (
    DAY_END,
    HIGH,
    ISSUE_MAX_AGE,
    LEVEL_MAX_AGE,
    NO_RATING,
    WORDS,
    Level,
    MapZone,
    ski_hours,
    sounds_high,
)
from ski_planner.backcountry.place import Ended
from ski_planner.skiday import MOUNTAIN_TIME


class FeedError(Exception):
    """An answer that gives no level. The text is a short code, and never text
    or a level of the center: it can go to a log."""


BANDS = ("lower", "middle", "upper")
# The names of the rules for them, in the same order.
BAND_NAMES = dict(zip(BANDS, shared.BANDS, strict=True))
NO_RATING_WORD = "No rating"
NO_RATING_CODES = (-1, 0)
MAP_MAX_AGE = LEVEL_MAX_AGE  # how long the rules use a level of the map
# What a value of a stored copy can raise. One bad reading never hides another.
BAD_ITEM = (FeedError, KeyError, TypeError, AttributeError, ValueError, OverflowError)
# In a text on danger, each "high" and each "extreme" counts. The two lists below are
# the whole of what does not. In doubt a word counts, and then there is no call.
LONGEST_RATING = 40
LEAST_WORDS = 5  # our own number: a text with fewer words is a label, not a sentence
SCALE_TEXTS = {word.lower() for word in (NO_RATING_WORD, *WORDS.values())}
# What ends a part of a sentence. "Danger: high. Winds ..." is not about high winds.
BREAKS = re.compile(r"<[^>]*>|&(?!nbsp;)[a-zA-Z]{1,31};|[^\w\s&;#'\u2019-]|\s[-]+\s|[\r\n]+")
# These count before any other word is looked at: "Danger is high winds and heavy snow" can
# be a High with a full stop left out. In the second one no other level and no joining word
# may stand between: "high wind slab avalanche danger". A colon is "|:" here: what stands
# after "danger:" is the danger, also in "danger: high temps and rain".
SURELY_HIGH = re.compile(
    r"\b(?:danger|hazard|rating|risk)(?: levels?)?(?: (?:is|are|remains?|stays?|will be|be))"
    r"(?: (?:now|still|again|at|to|rated|very))* (?:high|extreme)\b"
    r"|(?<!\bnot )(?<!\bnever )(?<!\bno longer )(?<!\bisn t )(?<!\bbe )\b(?:high|extreme)"
    r"(?: (?!(?:low|moderate|considerable|and|or|but|with|while|than|on|in|near|of)\b)\w+){0,3}"
    r" (?:danger|hazard)\b"
    r"|\b(?:danger|hazard|rating|risk)(?: (?!(?:low|moderate|considerable)\b)\w+){0,4}"
    r" \|:(?: \|)* (?:high|extreme)\b"
    r"|\b(?:danger|hazard|rating|risk)(?: \w+){0,5} as (?:high|extreme)\b"
    r"|\bvery dangerous\b|(?<!\bno )\bavalanche (?:warnings?|watch(?:es)?)\b"
    r"|\bhighest (?:level|rating|step) (?:of|on) (?:\w+ ){1,3}scale\b"
)
BARE_TAG = re.compile("</?(?:p|b|i|em|strong|span|div|br|h[1-6]) ?/?>", re.IGNORECASE)
# A warning is over only when this is the whole text. This list stays closed: with one word,
# one sentence or a question mark more, the text counts as a warning that is in force.
WARNING_OVER = frozenset(
    f"{the}avalanche {name} {ends}"
    for the in ("", "the ")
    for name in ("warning", "watch")
    for ends in ("expired", "has expired", "ended", "has ended")
)
NOT_HIGH = re.compile(
    r"(?<!\bif )\b(?:not|never|no longer|isn t|won t be)(?: at| be)? (?:high|extreme)\b"
    r"(?: n?or (?:high|extreme)\b)?"
)
# With one of these the danger can be High later, or here and not there.
_LATER = (
    r"yet|until|till|but(?! (?:small|loose)\b)|except|later|soon|unless|only|however|while|by"
    r"|then|when|if|still|again|remain\w*|continu\w+|expect\w*|chang\w+|rises?|rising|risen|rose"
    r"|increas\w+|becom\w+|climb\w*|worsen\w*|reach\w*|higher|morning|noon|midday|afternoon"
    r"|evening|tonight|overnight|tomorrow|above|below|elsewhere|valleys?|ridge\w*|unchanged|north\w*|south\w*|east\w*|west\w*"
)
LATER = re.compile(rf"\b(?:{_LATER})\b")
NOT_FOR_LONG = re.compile(rf"\b(?:{_LATER}|was)\b")
# A High that is over, and the level of now beside it. "Yesterday" alone says nothing of
# today: "it has not come down to moderate".
WAS_HIGH = re.compile(
    r"\b(?:dropped|fell|decreased|eased) from (?:high|extreme) to (?=(?:low|moderate|considerable)\b)"
    r"|\byesterday(?: \w+){0,4} was (?:high|extreme)\b(?=.*\b(?:today|now)"
    r"(?: (?:it|the (?:avalanche )?(?:danger|hazard|rating)))? (?:is|has dropped to|is down to)"
    r" (?:low|moderate|considerable)\b)"
)
# Words for the ground, the weather and the forecast itself.
NO_RATING_WORDS = re.compile(
    r"\bhigh (?:elevations?|altitudes?|alpine|country|mountains?|peaks?|summits?|ridges?"
    r"|ridgelines?|ridgetops?|winds?|gusts?|temperatures?|temps?|pressure|clouds?|humidity"
    r"|precipitation|snowfall|angles?|consequences?|uncertainty|confidence"
    r"|degree of (?:uncertainty|confidence)|freezing levels?|snow levels?)\b"
    r"|\b(?:uncertainty|confidence)(?: (?!danger|hazard|rat(?:ing|ed))\w+){0,4}"
    r" (?:is|remains)(?: very)? high\b"
    r"|\bextreme (?:terrain|cold|winds?|temperatures?|weather)\b"
)
HIGH_WORD = re.compile(r"\b(?:high|extreme)\b")
ON_DANGER = re.compile(
    r"\b(?:danger\w*|hazard\w*|rat(?:ing|ings|ed)|likelihood"
    r"|avalanche (?:conditions?|risk|potential))\b"
)
SAYS_4_OR_5 = re.compile(
    r"\b(?:danger|hazard|level|rating)(?: (?:level|rating|is|now|at|of|will|be))*"
    r" (?:4|5|four|five|iv|v)\b"
)
LONGEST_TEXT = 300  # our own number, for a name or a link
# The whole list. Another name with "id" in it can hold a level: "rating_id".
NO_RATING_KEYS = ("id", "zone_id", "center_id", "name", "url", "link", "author")
DAYS = ("current", "tomorrow")
# A field with one of these in its name can hold a level. The app of the center names
# no other field of a forecast like this, but the danger and its text.
LEVEL_NAMES = ("danger", "rating", "upper", "middle", "lower", "alpine", "treeline")
DANGER_TEXT = "danger_level_text"
MAP_TEXTS = ("danger", DANGER_TEXT)  # the words of the map beside its danger_level
# Only the digits 0 to 9, and nothing after the date but a time.
FULL_DATE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"([T ][0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})?)?"
)


@dataclass(frozen=True)
class Center:
    id: str  # in our data
    feed_id: str  # in the feed
    name: str


NWAC = Center(shared.NWAC, "NWAC", "Northwest Avalanche Center")
# Each center of places.AVALANCHE_CENTERS. Of the others we read the map only, for the outlines of
# their zones. Nobody has asked the feed for them yet, so their names in it are not checked.
MAPS = (
    NWAC,
    Center("coaa", "COAA", "Central Oregon Avalanche Center"),
    Center("wac", "WAC", "Wallowa Avalanche Center"),
)


@dataclass(frozen=True)
class Zone:
    id: int
    name: str
    highest: object = field(repr=False)  # the level on the map, as it came

    @property
    def has_level(self) -> bool:
        """A whole number of the scale, or a number for "No rating"."""
        return type(self.highest) is int and self.highest in (*NO_RATING_CODES, *WORDS)

    @property
    def is_below_high(self) -> bool:
        return type(self.highest) is int and NO_RATING < self.highest < HIGH


def _map(value: object) -> Mapping:
    if not isinstance(value, Mapping):
        raise FeedError("other_shape")
    return value


def _list(value: object) -> list:
    if not isinstance(value, list):
        raise FeedError("other_shape")
    return value


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FeedError("credit_missing")
    return value.strip()


def can_be_stored(text: str) -> bool:
    """A name or a link that the storage takes. PostgreSQL refuses a NUL and half
    of a sign, and the whole copy with it. No name or link needs a control sign."""
    is_odd = any(unicodedata.category(sign) in ("Cc", "Cs") for sign in text)
    return len(text) <= LONGEST_TEXT and not is_odd


def time_of(value: object) -> datetime:
    """A time with its offset. A time without one is not guessed."""
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise FeedError("time_unreadable") from None
    if at.utcoffset() is None:
        raise FeedError("time_unreadable")
    try:
        shared.utc(at)
    except OverflowError:  # a year that UTC cannot hold
        raise FeedError("time_unreadable") from None
    return at


def zones(layer: object, center: Center) -> dict[str, Zone]:
    """The zones of the center by name, from its map layer."""
    found: dict[str, Zone] = {}
    for item in _list(_map(layer).get("features")):
        item = _map(item)
        about = _map(item.get("properties"))
        if about.get("center_id") != center.feed_id:
            continue
        number, name, level = item.get("id"), about.get("name"), about.get("danger_level")
        if type(number) is not int or not isinstance(name, str):
            raise FeedError("other_shape")
        if name in found:
            raise FeedError("zone_twice")
        found[name] = Zone(number, name, level)
    return found


def _rating(value: object) -> dict:
    if type(value) is int and value in WORDS:
        return {"danger": value, "rating": WORDS[value]}
    if type(value) is int and value in NO_RATING_CODES:
        return {"danger": NO_RATING, "rating": NO_RATING_WORD}
    # Not a level. Its word stays when it may be High, and then it stops the call.
    return {"danger": None, "rating": WORDS[HIGH] if sounds_high(value) else None}


# This one and _holds_high do not call themselves: an answer can have very many
# levels of brackets.
def _dicts(answer: object, *, with_tomorrow: bool = True) -> Iterator[Mapping]:
    to_do = [answer]
    while to_do:
        part = to_do.pop()
        if isinstance(part, Mapping):
            if not with_tomorrow and part.get("valid_day") == "tomorrow":
                continue
            yield part
            to_do.extend(part.values())
        elif isinstance(part, list):
            to_do.extend(part)


def _is_on_danger(key: object) -> bool:
    return "danger" in str(key).lower()


def _names_a_level(key: object) -> bool:
    name = str(key).lower().replace("operating", "")
    return any(part in name for part in LEVEL_NAMES)


def _sign(code: re.Match) -> str:
    number = int(code[1]) if code[1] else int(code[2], 16)
    return chr(number) if number < 0x110000 else " "


def _no_numbers(text: str) -> str:
    return re.sub("&#(?:([0-9]{1,7})|[xX]([0-9a-fA-F]{1,6}));", _sign, text)


def _plain(text: str) -> str:
    """Small letters, with no accents, marks, tags or signs that nobody can see. A
    sign of HTML by its number is that sign, and one by its name is a space."""
    text = re.sub("<[^>]*>|&[a-zA-Z]{1,31};", " ", _no_numbers(text))
    signs = unicodedata.normalize("NFKD", text)
    text = "".join(x for x in signs if unicodedata.category(x) not in ("Mn", "Cf"))
    return re.sub(r"[\s:*_\"'()\-\u2013\u2014\u2019]+", " ", text.lower()).strip()


def _is_warning_over(text: str) -> bool:
    """The whole text is one of the closed sentences, with or without its full stop. Only a
    tag with nothing in it but its name goes first. What is left of < and >, a sign by its
    name, and each sign that is not ASCII can say more, so then the warning is in force."""
    text = _no_numbers(BARE_TAG.sub(" ", text))
    has_more = not text.isascii() or any(sign in text for sign in "<>&")
    return not has_more and _plain(text).removesuffix(".") in WARNING_OVER


def _text_says_high(text: str, *, is_on_danger: bool = True) -> bool:
    """Each "high" counts but for the lists above, and what is surely a High counts before
    them. A text whose field has no name for danger must speak of it itself: "stay high on
    the ridge" is an advice."""
    plain = _plain(text)
    lines = re.sub("<[^>]*>", " | ", _no_numbers(text)).split(":")
    parts = " |: ".join(" | ".join(map(_plain, BREAKS.split(x))) for x in lines)
    parts = re.sub(" +", " ", parts)
    if _is_warning_over(text):
        return False
    if SURELY_HIGH.search(parts):
        return True
    if len(plain.split()) < LEAST_WORDS and len(plain) <= LONGEST_RATING:
        return sounds_high(text) or sounds_high(plain)
    if not is_on_danger and len(plain) > LONGEST_RATING and not ON_DANGER.search(plain):
        return False
    if not LATER.search(plain):
        parts = WAS_HIGH.sub(" | ", parts)
    parts = NO_RATING_WORDS.sub(" | ", parts)
    if not NOT_FOR_LONG.search(plain):
        parts = NOT_HIGH.sub(" | ", parts)
    return bool(HIGH_WORD.search(parts))


def _is_normal_text(text: str) -> bool:
    """A danger text that may stand beside levels below High: nothing, a word of the
    scale, or a sentence that says no level of its own. Each other label is refused,
    because a level has too many spellings: "four", "IV", "red". So is a letter that
    only looks like one of ours."""
    plain = _plain(text)
    if not plain or plain in SCALE_TEXTS or _is_warning_over(text):
        return True
    is_odd = any(sign.isalpha() and not sign.isascii() for sign in plain)
    return not is_odd and len(plain.split()) >= LEAST_WORDS and not SAYS_4_OR_5.search(plain)


def _holds_high(value: object, *, is_on_danger: bool = True) -> bool:
    to_do = [value]
    while to_do:
        part = to_do.pop()
        if isinstance(part, Mapping):
            # A rating for the day after is not read, also not here.
            if part.get("valid_day") != "tomorrow":
                to_do.extend(v for key, v in part.items() if key not in NO_RATING_KEYS)
        elif isinstance(part, list):
            to_do.extend(part)
        elif isinstance(part, str):
            if _text_says_high(part, is_on_danger=is_on_danger):
                return True
        elif sounds_high(part):
            return True
    return False


def _is_empty(value: object) -> bool:
    """Nothing at all: null, "", [], {}, or an object with only such values. Each
    other form counts as something, also false and a list with a null in it."""
    to_do = [value]
    while to_do:
        part = to_do.pop()
        if isinstance(part, Mapping):
            to_do.extend(part.values())
        elif part is not None and part != "" and part != []:
            return False
    return True


def _has_warning(part: Mapping) -> bool:
    return any("warning" in str(key).lower() and not _is_empty(v) for key, v in part.items())


def has_warning(answer: object) -> bool:
    """A field with "warning" in its name that is not empty. We do not know the
    words of a warning, so each one can stand for a High that no number shows."""
    return any(map(_has_warning, _dicts(answer)))


def may_hold_high(answer: object) -> bool:
    """For an answer that nobody can read: is there a High or an Extreme in it?
    All that stands under one of LEVEL_NAMES counts. When no name has "danger", it
    has a new name, and then all values count."""
    parts = _dicts(answer, with_tomorrow=False)
    fields = [(key, value) for part in parts for key, value in part.items()]
    if not any(_is_on_danger(key) for key, _ in fields):
        return _holds_high(answer, is_on_danger=False)
    return any(_holds_high(value) for key, value in fields if _names_a_level(key))


def _is_understood(value: object) -> bool:
    is_level = type(value) is int and value in (*NO_RATING_CODES, *WORDS)
    return is_level or says_nothing_on_danger(value)


def has_unknown_level(answer: object) -> bool:
    """For an answer that nobody can read: does a value that we do not understand
    stand where a level can be? "four" is one, an empty band is not. An answer with
    no danger at all is one too, but not a summary, which never has bands."""
    if not isinstance(answer, Mapping):
        return True
    fields = [
        (key, value)
        for part in _dicts(answer, with_tomorrow=False)
        for key, value in part.items()
        if part is not answer or key != DANGER_TEXT or not isinstance(value, str)
    ]
    about, is_summary = answer.get(DANGER_TEXT), answer.get("product_type") == "summary"
    if isinstance(about, str) and not is_summary and not _is_normal_text(about):
        return True
    if "danger" not in answer and not any(_names_a_level(key) for key, _ in fields):
        return not is_summary
    to_do = [value for key, value in fields if _names_a_level(key)]
    while to_do:
        part = to_do.pop()
        if isinstance(part, Mapping):
            if part.get("valid_day") == "tomorrow":
                continue
            for key, value in part.items():
                is_day = key == "valid_day" and value in DAYS
                if key not in NO_RATING_KEYS and not is_day:
                    to_do.append(value)
        elif isinstance(part, list):
            to_do.extend(part)
        elif not _is_understood(part):
            return True
    return False


def highs_on_map(layer: object, center: Center) -> set[str]:
    """The names of the zones of the center that may be High on its map, also
    when the rest of the map cannot be read. "" is a zone with no name."""
    found = set()
    for about in _dicts(layer):
        whose = about.get("center_id")
        if isinstance(whose, str) and whose.strip() and whose != center.feed_id:
            continue
        is_high = any(_is_on_danger(key) and _holds_high(v) for key, v in about.items())
        # The words beside its number. When we do not know them, they can say High.
        texts = [about.get(key) for key in MAP_TEXTS]
        is_odd = any(
            isinstance(x, str) and not _is_normal_text(x) and _plain(x) != "none" for x in texts
        )
        if is_high or is_odd or _has_warning(about):
            name = about.get("name")
            found.add(name if isinstance(name, str) and can_be_stored(name) else "")
    return found


def says_nothing_on_danger(value: object) -> bool:
    """A field that we do not know may stay beside the bands only when its value
    can not be a level: it is empty, true or false, or a full date. This is the
    whole list. Any other text is refused, because a level has too many spellings:
    "four", "IV", "red", or "High" with a letter that only looks like one."""
    if value is None or type(value) is bool or value in ("", [], {}):
        return True
    if not isinstance(value, str):
        return False
    return not value.strip() or _is_full_date(value)


def _is_full_date(text: str) -> bool:
    if not FULL_DATE.fullmatch(text):
        return False
    try:
        datetime.fromisoformat(text)
    except ValueError:  # month 13
        return False
    return True


def reading(product: object, zone: Zone, center: Center, read_at: datetime) -> dict:
    """One forecast as plain JSON (docs/backcountry-feed.md), or a FeedError."""
    product = _map(product)
    if not zone.has_level:
        raise FeedError("map_level_unreadable")
    if product.get("product_type") != "forecast":
        raise FeedError("not_a_forecast")
    if product.get("status") != "published":
        raise FeedError("not_published")
    if _map(product.get("avalanche_center")).get("id") != center.feed_id:
        raise FeedError("other_center")
    mine = [z for z in _list(product.get("forecast_zone")) if _map(z).get("id") == zone.id]
    if len(mine) != 1:
        raise FeedError("other_zone")
    # A day or a band with a name that we do not know can hold the higher rating.
    days = [_map(day) for day in _list(product.get("danger"))]
    if any(day.get("valid_day") not in DAYS for day in days):
        raise FeedError("day_not_known")
    current = [day for day in days if day["valid_day"] == "current"]
    if len(current) != 1:
        raise FeedError("no_single_current_rating")
    for key, value in current[0].items():
        if key in (*BANDS, "valid_day", *NO_RATING_KEYS):
            continue
        if not says_nothing_on_danger(value):
            raise FeedError("band_not_known")
    # The same for a level at another place of the answer.
    others = {key: value for key, value in product.items() if key != "danger"}
    about = others.get(DANGER_TEXT)
    if isinstance(about, str):  # a normal field, with words for people
        del others[DANGER_TEXT]
    for part in _dicts(others):
        for key, value in part.items():
            if _names_a_level(key) and not says_nothing_on_danger(value):
                raise FeedError("level_not_known")
    issued, expires = time_of(product.get("published_time")), time_of(product.get("expires_time"))
    if expires <= issued:
        raise FeedError("time_unreadable")
    link = _text(mine[0].get("url"))
    if not link.startswith("https://") or not can_be_stored(link):
        raise FeedError("credit_missing")
    ratings = {band: _rating(current[0].get(band)) for band in BANDS}
    # The map of the center shows one level for each zone. If it is higher than
    # each band here, one of the two is not up to date, and we do not choose: no
    # band has a level then. The level of the map stays, so a High stops the call.
    highest = max((r["danger"] or 0 for r in ratings.values()), default=0)
    # The code is the same for a warning, because it goes into the log.
    is_odd = isinstance(about, str) and (_text_says_high(about) or not _is_normal_text(about))
    if highest < HIGH and (is_odd or has_warning(product)):
        raise FeedError("level_not_known")
    map_danger = None
    if zone.highest > highest:
        map_danger = zone.highest
    return {
        "center": center.id,
        "center_name": center.name,
        "zone": zone.name,
        "link": link,
        "issued": issued.isoformat(),
        "expires": expires.isoformat(),
        "read_at": read_at.isoformat(),
        "ratings": ratings,
        "map_danger": map_danger,  # only when it is higher than each band
    }


def last_ski_day(issued: datetime) -> date:
    """The last ski day that a "current" rating can speak for. From 17:00 on it
    is the next day. Before that it is the day itself, and a rating that comes
    out after 07:00 does not cover all of it, so it gives no level at all."""
    local = issued.astimezone(MOUNTAIN_TIME)
    is_evening = local.time() >= DAY_END
    return local.date() + timedelta(days=1) if is_evening else local.date()


def high_ends(item: Mapping) -> datetime:
    """How long a High of a forecast can count: to its end time, or 72 hours after
    its issue time when that is earlier, because an end time can be wrong. The one
    place for this limit, also for what stays in the storage."""
    issued, expires = time_of(item["issued"]), time_of(item["expires"])
    try:
        return min(expires, issued + ISSUE_MAX_AGE)
    except OverflowError:  # the last days that a clock can hold
        return expires


def possible_ends(item: Mapping) -> datetime:
    """The same for a High with no issue time: 72 hours after its read time."""
    return time_of(item["read_at"]) + ISSUE_MAX_AGE


def has_high(item: Mapping, now: datetime) -> bool:
    """A reading that may hold a High or Extreme that is not over, and that is
    not older than the rules let it count."""
    try:
        ratings = [item["ratings"][band] for band in BANDS]
        values = [item["map_danger"], *(r[key] for r in ratings for key in ("danger", "rating"))]
        is_over = high_ends(item) < now or time_of(item["expires"]) <= now
        return not is_over and any(map(sounds_high, values))
    except BAD_ITEM:
        return False


def highest(item: Mapping) -> int:
    return max(item["ratings"][band]["danger"] or 0 for band in BANDS)


def is_answer(item: Mapping, now: datetime) -> bool:
    """A forecast that says what the danger is now: each band can be read, the
    map agrees, and it is out and not over."""
    return (
        is_complete(item)
        and item["map_danger"] is None
        and time_of(item["issued"]) <= now < time_of(item["expires"])
    )


def has_all_bands(product: object, zone: Zone, center: Center, now: datetime) -> bool:
    """For a map with no level that we can read: does this answer alone say a level
    for each band, and is it one of now? "No rating" says none."""
    try:
        item = reading(product, replace(zone, highest=NO_RATING), center, now)
        levels = [item["ratings"][band]["danger"] for band in BANDS]
        return is_answer(item, now) and NO_RATING not in levels
    except BAD_ITEM:
        return False


def is_calm(item: Mapping, seen_at: object, now: datetime) -> bool:
    """A forecast that came out after a High was last seen, and that has no High:
    each band and the map have a level below it. The map and the bands may differ,
    so this can give no level. It only says that the old High is over. A band with
    no rating, or one that nobody can read, could still hold it."""
    try:
        levels = [item["ratings"][band]["danger"] for band in BANDS]
        if item["map_danger"] is not None:
            levels.append(item["map_danger"])
        is_low = all(x is not None and NO_RATING < x < HIGH for x in levels)
        issued = time_of(item["issued"])
        return is_low and time_of(seen_at) < issued <= now < time_of(item["expires"])
    except BAD_ITEM:
        return False


def is_newer(item: Mapping, old: Mapping) -> bool:
    """Issued at the same time as the old one, or later."""
    return time_of(item["issued"]) >= time_of(old["issued"])


def age_of(at: object, now: datetime) -> timedelta:
    """The age of a time of the copy, which is a text there."""
    return shared.age(time_of(at), now)


def is_complete(item: Mapping) -> bool:
    """Each band could be read. "No rating" is an answer too."""
    return all(item["ratings"][band]["danger"] is not None for band in BANDS)


def _of_item(item: Mapping, ski_day: date) -> list[Level]:
    issued = time_of(item["issued"])
    other_day = ski_day > last_ski_day(issued)
    on_map = item["map_danger"]
    found = []
    for band in BANDS:
        rating = item["ratings"][band]
        level = Level(
            center=item["center"],
            zone=item["zone"],
            band=BAND_NAMES[band],
            danger=rating["danger"],
            issued=issued,
            valid_from=issued,
            valid_to=time_of(item["expires"]),
            read_at=time_of(item["read_at"]),
            center_name=item["center_name"],
            rating=rating["rating"],
            link=item["link"],
            is_guess=on_map is None and rating["danger"] is None,
        )
        # With no number, a level gives no line and no rank, and does not show.
        # Its word still stops the call when it is High or Extreme.
        if on_map is not None:
            level = replace(level, danger=None, rating=WORDS[on_map])
        if other_day:
            number = rating["danger"] if on_map is None else on_map
            if number is None or number < HIGH:
                continue
            level = replace(level, danger=None)
        found.append(level)
    return found


def is_covered(item: Mapping, ski_day: date) -> bool:
    """A forecast that has the same High covers this ski day to its end, so its
    own levels are there. A time that nobody can read covers nothing."""
    if item.get("until") is None:
        return False
    try:
        return time_of(item["until"]) >= ski_hours(ski_day)[1]
    except BAD_ITEM:
        return False


def _of_possible(item: Mapping) -> Level:
    """No number, no times and no band: it gives no line, and its place has no
    level. The word stops the call when it is High."""
    return Level(
        center=item["center"],
        zone=item["zone"],
        band="",
        danger=None,
        issued=None,
        valid_from=None,
        valid_to=None,
        read_at=time_of(item["read_at"]),
        center_name=item["center_name"],
        rating=item["word"],
        link="",
        newest_not_read=True,
        is_guess=item.get("is_guess") is True,
    )


def zones_on_map(copy: Mapping | None) -> list[MapZone]:
    """The zones that the last map had below High, for Inputs.zones_on_map."""
    found = []
    for item in (copy or {}).get("zones_on_map") or ():
        try:
            at = time_of(item["read_at"])
            latest = _latest_now(copy)
            found.append(MapZone(item["center"], item["zone"], item["danger"], at, latest))
        except BAD_ITEM:
            continue
    return found


def ended(copy: Mapping | None) -> list[Ended]:
    """The readings that the storage has deleted at their end, for Inputs.ended."""
    found = []
    for item in (copy or {}).get("ended") or ():
        try:
            band, at = BAND_NAMES[item["band"]], time_of(item["ended"])
            found.append(Ended(item["center"], item["zone"], band, at))
        except BAD_ITEM:
            continue
    return found


def _latest_now(copy: Mapping) -> datetime | None:
    """From forecast_store.for_page: the latest time that it can be now."""
    try:
        return time_of(copy["latest_now"])
    except BAD_ITEM:
        return None


def levels(copy: Mapping | None, ski_day: date) -> list[Level]:
    """The levels of the copy for the rules. A reading that cannot be read gives
    none, so its place has no level."""
    found: list[Level] = []
    copy = copy or {}
    for item in copy.get("possible_high") or ():
        try:
            if not is_covered(item, ski_day):
                found.append(_of_possible(item))
        except BAD_ITEM:
            continue
    # A held reading is old: the newest forecast could not be read.
    items = [(item, False) for item in copy.get("readings") or ()]
    items += [(item, True) for item in copy.get("held") or ()]
    for item, is_held in items:
        try:
            of_item = _of_item(item, ski_day)
            found += [replace(x, newest_not_read=True) for x in of_item] if is_held else of_item
        except BAD_ITEM:
            continue
    latest = _latest_now(copy)
    return [replace(x, latest_now=latest) for x in found]
