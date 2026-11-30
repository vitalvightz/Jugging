"""Word-level spelling recovery for free-text injury notes.

Athletes type injury notes fast and on phones, so "shoudler pain", "sprained
ankel" or "neck strian" are common. The injury parser matches body areas and
injury types against exact vocabulary (``LOCATION_MAP``, ``INJURY_SYNONYM_MAP``
and the triage/red-flag maps), so a single typo used to drop the area or type
completely.

``correct_injury_spelling`` repairs those typos one word at a time, before
negation handling and matching run. A word is only replaced when *all* of the
following hold:

* it is an unknown alphabetic word of at least four letters. A word is known
  when it is injury vocabulary, a common word ("angle", "heal", "feel"), or
  appears anywhere in the app's own injury/triage tables or data banks, so
  real terms such as "detachment", "grade" or "shortness" are never rewritten;
* it is within a small Damerau-Levenshtein distance (a swapped pair of letters
  counts as one edit) of injury vocabulary: one edit, or two edits for words
  of eleven letters or more. That keeps every accepted match at
  roughly the 80-90% similarity the parser's original fuzzy thresholds aimed
  for, but measured per word instead of against the whole sentence;
* every closest candidate means the same thing ("shoulde" -> "shoulder" or
  "shoulders" is fine; "tigh" -> "tight" or "thigh" is ambiguous and is left
  alone), and no common word is just as close;
* four-letter words keep their first letter, because short words have many
  one-edit neighbours;
* inflections of known words ("flares", "aching", "tighter") are real words,
  not typos, and are kept.

Neighbouring words break ties: a candidate that completes a known phrase wins
("rotater cuff" -> rotator), a word after "my"/"left"/"right" is read as a
body part ("left angkle" -> ankle, not "angle"), and between two injury
words a triage term wins ("concusion" -> concussion, not contusion) because
missing a red flag is worse than asking one extra question.

The function is deterministic, cached and works with or without spaCy, so the
API (which runs without spaCy) and the planner workers recover the same typos.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Iterable

try:  # rapidfuzz is a runtime dependency; keep a pure-Python fallback anyway.
    from rapidfuzz.distance import DamerauLevenshtein as _DamerauLevenshtein
except ImportError:  # pragma: no cover - exercised only without rapidfuzz
    _DamerauLevenshtein = None

_WORD = re.compile(r"[a-z]+")
_MIN_LENGTH = 4

# Common English and combat-sports/training words that must never be "fixed"
# into injury vocabulary. Most of these sit one edit away from a body part or
# injury word ("angle"/"ankle", "heal"/"heel", "feel"/"heel", "tight"/"thigh"
# are handled by vocabulary, "train"/"strain", "spin"/"shin", ...). The list
# only needs words that are plausible in an injury note.
COMMON_WORDS = frozenset("""
about above across after again against ago almost alone along already also
although always among angle angles angled another answer anything anyway
area areas around asked away awful awkward awkwardly
baby bad badly bang banged bare barely base based basic bear became because
become been before began begin being believe below bend bending bends bent
best better between big bigger bike bit bite bitten black blade bled bleed
bleeding block blocked blocking blow blows blue bodies body bone bones both
bother bothered bothering bottom bout bouts bowl box boxed boxing brace braced
brake bread break breath breathe breathing brought brush build built bump
bumped bunch burn burning burns busy
call called calls came camp cannot care cares careful carry case cause caused
causing certain chair change changed check checked chest choke clean clear
climb climbing clinch close closed coach coaching cold come comes coming
compete competing completely condition contact cool could couple course cover
crack crash crawl cross crunch curl curls cycle cycling
daily damage damaged dance dark date dead deadlift deadlifts deal dear deep
definitely degree delay did didn diet different difficult dinner doctor does
doing done door double down drill drilling drills drive drop dropped drove
during dull
each early easier easily easy eating either else end ended ending enough
entire especially even evening event ever every everything exact exactly
except exercise exercises extra
face fact fair fairly fall falling fallen falls far fast feel feeling feels
feet fell felt few fight fighter fighting fights fill final finally find fine
finger finish first fist five fixed flat flex flexed floor focus follow food
foot form forward found four free fresh from front full fully fun
game gave gear general gentle get gets getting give given gives giving glove
gloves goes going gone good got grab grip gripped ground grow
had half hand handle hands happen happened happens happy hard harder hardly
has have having head heal healed healing heals health hear heard heart heavy
held help helped helps here high him hit hits hitting hold holding home hook
hooks hope hopefully hot hour hours house how however huge
idea ill impact into its itself
jab jabs job jog jogging join joined joint joints jump jumped jumping jumps
just
keep keeping keeps kept kick kicked kicking kicks kind knew knock knocked
know known
land landed landing lands large last late lately later least leave led left
less let level lever lift lifted lifting lifts light like likely limp line
list little live load loaded long longer look looked looking looks lose lost
lot lots loud love low lower lunge lunges
made main make makes making many match matches maybe mean meant medium
mild mind minute minutes miss missed mobility moment month months more
morning most mostly mount move moved movement moves moving much must
near nearly need needed needs never next nice night nights none normal
normally note nothing notice noticed now
off often okay once one only onto open opened other others our out outside
over own
pad pads part partly partner past pay people perhaps period physio pick
place plan plank play played playing plus point points position possible
post power practice press pressed pretty previous probably pull pulling
punch punched punches punching push pushed pushing put
quick quickly quite
race rain ran range rather reach read ready real really reason recent
recently recover recovered recovery regular rest rested resting right ring
road roll rolls round rounds routine row rowing rows rugby run running runs
said same sat saw say says season second seconds see seem seemed seems seen
self session sessions set sets several shake shape share shine short shot
should show shown sick side sign since single sit sitting six size skip
sleep sleeping slept slight slightly slip slipped slow slowly small soft some
something sometimes soon sort space spar sparred sparring sparing speed spin
spinning sport sports spot sprint sprinting sprints squat squats squatting
stage stairs stand standing start started starting state stay step steps
still stood stop stopped straight strange strength stretch stretched
stretches stretching strike strikes striking strong stuff such sudden
suddenly sure sweep swim swimming
table take taken takes taking talk tall tape taped tell tend tends tennis
than that their them then there these they thick thin thing things think
this those though thought three through throw throwing thrown throws time
times tire tired tiring today together told too took top total touch tough
toward towards train trained training trains tried tries trip tripped trust
try trying turn turning twice two type
under until upon upper used useful using usual usually
very
wait wake walk walked walking walks wall want wanted warm warmed warmup was
watch water way weak wear week weekend weeks weight weights well went were
what whatever when where whether which while white who whole why wide will
win with within without woke won word words work worked working workout
workouts works world worried worse worst would wrap wrapped wraps write wrong
yard year years yes yesterday yet you young your
""".split())

_SIDE_WORDS = ("left", "right", "both", "bilateral")
_BODY_PART_LEADERS = frozenset({*_SIDE_WORDS, "my", "his", "her", "their"})


def _distance(a: str, b: str, cutoff: int) -> int:
    if _DamerauLevenshtein is not None:
        return _DamerauLevenshtein.distance(a, b, score_cutoff=cutoff)
    # Optimal string alignment distance (adjacent transpositions count once).
    if abs(len(a) - len(b)) > cutoff:
        return cutoff + 1
    previous2: list[int] = []
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i] + [0] * len(b)
        for j, char_b in enumerate(b, 1):
            cost = char_a != char_b
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and char_a == b[j - 2] and a[i - 2] == char_b:
                current[j] = min(current[j], previous2[j - 2] + 1)
        previous2, previous = previous, current
    return min(previous[-1], cutoff + 1)


def _add_phrases(vocabulary: dict[str, set[str]], phrases: Iterable[str], meaning_of) -> None:
    for phrase in phrases:
        words = _WORD.findall(str(phrase).lower())
        if not words:
            continue
        if len(words) == 1:
            vocabulary.setdefault(words[0], set()).add(meaning_of(phrase))
        else:
            # A word that only appears inside a phrase ("rotator" in
            # "rotator cuff") means itself: fixing it lets the phrase match.
            for word in words:
                vocabulary.setdefault(word, set()).add(f"word:{word}")


@lru_cache(maxsize=1)
def _vocabulary() -> dict[str, frozenset[str]]:
    """Injury vocabulary word -> the meanings a correction to it would carry."""
    from . import injury_danger_terms, injury_negation, injury_scoring, injury_synonyms

    vocabulary: dict[str, set[str]] = {}
    _add_phrases(vocabulary, injury_synonyms.LOCATION_MAP,
                 lambda alias: f"location:{injury_synonyms.LOCATION_MAP[alias]}")
    for canonical, synonyms in injury_synonyms.INJURY_SYNONYM_MAP.items():
        if canonical == "unspecified":
            continue
        _add_phrases(vocabulary, [canonical, *synonyms], lambda _phrase, c=canonical: f"type:{c}")
    _add_phrases(vocabulary, injury_synonyms.TRIAGE_CATEGORY_MAP,
                 lambda phrase: f"triage:{injury_synonyms.TRIAGE_CATEGORY_MAP[phrase]}")
    _add_phrases(vocabulary, injury_synonyms.STRUCTURAL_RED_FLAG_MAP, lambda phrase: f"word:{phrase}")
    _add_phrases(vocabulary, injury_scoring.MEDICAL_MAP,
                 lambda term: f"type:{injury_scoring.MEDICAL_MAP[term][0]}")
    for label, aliases in injury_danger_terms._MEDICAL_SYMPTOM_PHRASES.items():
        _add_phrases(vocabulary, aliases, lambda _phrase, c=label: f"triage:{c}")
    _add_phrases(vocabulary, injury_danger_terms.DANGER_TERM_ROUTES,
                 lambda term: f"triage:{injury_danger_terms.DANGER_TERM_ROUTES[term]['category']}")
    hint_sets = (
        injury_scoring.RED_FLAG_TERMS,
        injury_synonyms.SORENESS_HINTS,
        injury_synonyms.STIFFNESS_HINTS,
        injury_synonyms.TIGHTNESS_HINTS,
        injury_synonyms.TENDONITIS_REQUIRED_HINTS,
        injury_synonyms.IMPINGEMENT_GATE_HINTS,
        injury_synonyms.IMPINGEMENT_LOW_SPECIFICITY,
        injury_negation._INJURY_SYMPTOM_TOKENS,
        *injury_synonyms.EXCLUSIVE_HINTS.values(),
        *injury_synonyms.SPINE_HINTS.values(),
        _SIDE_WORDS,
    )
    for hints in hint_sets:
        _add_phrases(vocabulary, hints, lambda phrase: f"word:{phrase}")
    resolved: dict[str, frozenset[str]] = {}
    for word, meanings in vocabulary.items():
        # A word with a real meaning (a body area, injury type or triage
        # category) is judged by that meaning; "word:" only marks a word that
        # matters as part of a phrase or hint.
        specific = {meaning for meaning in meanings if not meaning.startswith("word:")}
        resolved[word] = frozenset(specific or meanings)
    return resolved


@lru_cache(maxsize=1)
def _phrase_bigrams() -> frozenset[tuple[str, str]]:
    """Adjacent word pairs from multi-word injury phrases ("rotator cuff")."""
    from . import injury_synonyms

    phrases = [*injury_synonyms.LOCATION_MAP, *injury_synonyms.TRIAGE_CATEGORY_MAP,
               *injury_synonyms.STRUCTURAL_RED_FLAG_MAP]
    for synonyms in injury_synonyms.INJURY_SYNONYM_MAP.values():
        phrases.extend(synonyms)
    pairs: set[tuple[str, str]] = set()
    for phrase in phrases:
        words = _WORD.findall(str(phrase).lower())
        pairs.update(zip(words, words[1:]))
    return frozenset(pairs)


# Modules whose phrase tables (constants, sets, maps, compiled patterns) hold
# injury and triage wording. Every word in them is real and must not be
# rewritten into a different injury word: "retinal detachment" must never
# become "retinal attachment".
_TABLE_MODULES = (
    "injury_synonyms", "injury_scoring", "injury_negation", "injury_danger_terms",
    "injury_taxonomy", "injury_triage", "triage_features", "restriction_parsing",
    "injury_body_region", "injury_formatting",
)
_PROTECTED_WORDS_FILE = "injury_spelling_words.txt"
_REGEX_ESCAPE = re.compile(r"\\[A-Za-z]")
# Whole words only: letters glued to digits are IDs/hashes ("1dbafcf4"), not words.
_WORD_IN_TEXT = re.compile(r"(?<![a-z0-9])[a-z]+(?![a-z0-9])")
# UUIDs and content hashes in the data banks ("1dbafcf4-bbfb-...").
_HEX_ID = re.compile(r"(?<![a-z0-9])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![a-z0-9])|[0-9a-f]{16,}")


def _collect_words(value, words: set[str], depth: int = 0) -> None:
    if depth > 8:
        return
    if isinstance(value, re.Pattern):
        value = value.pattern
    if isinstance(value, str):
        # Drop regex escapes first so r"\bafc" does not yield a fake "bafc".
        words.update(_WORD_IN_TEXT.findall(_HEX_ID.sub(" ", _REGEX_ESCAPE.sub(" ", value).lower())))
    elif isinstance(value, dict):
        for key, item in value.items():
            _collect_words(key, words, depth + 1)
            _collect_words(item, words, depth + 1)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            _collect_words(item, words, depth + 1)


@lru_cache(maxsize=1)
def _protected_words() -> frozenset[str]:
    """Every word the app already uses: never a typo, never rewritten."""
    import importlib
    import json

    from .config import DATA_DIR

    words: set[str] = set(COMMON_WORDS)
    for name in _TABLE_MODULES:
        module = importlib.import_module(f".{name}", __package__)
        for attribute, value in vars(module).items():
            if attribute.lstrip("_").isupper() and not callable(value):
                _collect_words(value, words)
    try:
        _collect_words(json.loads((DATA_DIR / "regex_patterns.json").read_text(encoding="utf-8")), words)
    except (OSError, ValueError):
        pass
    try:
        lines = (DATA_DIR / _PROTECTED_WORDS_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    words.update(line.strip() for line in lines if line.strip() and not line.startswith("#"))
    return frozenset(word for word in words if word.isalpha())


@lru_cache(maxsize=1)
def _candidates() -> tuple[tuple[str, frozenset[str] | None], ...]:
    """Correction targets plus the common words that compete with them.

    Only everyday words compete: "ankel" is far more likely "ankle" than the
    exercise word "angel". Words from the app's tables and data banks are
    protected from being rewritten (see ``_protected_words``) but do not
    block a correction.
    """
    vocabulary = _vocabulary()
    targets = [(word, meanings) for word, meanings in vocabulary.items() if len(word) >= _MIN_LENGTH]
    competitors = [(word, None) for word in COMMON_WORDS
                   if word not in vocabulary and len(word) >= _MIN_LENGTH - 1]
    return tuple(targets + competitors)


def _allowed_edits(word: str) -> int:
    return 1 if len(word) <= 10 else 2


def _collapse_repeats(word: str) -> str:
    """"kneee" -> "knee", "paaain" -> "paain": a held key is one typo."""
    return re.sub(r"(.)\1{2,}", r"\1\1", word)


@lru_cache(maxsize=8192)
def _nearest(word: str) -> tuple[tuple[str, frozenset[str] | None], ...]:
    limit = _allowed_edits(word)
    best = limit + 1
    nearest: list[tuple[str, frozenset[str] | None]] = []
    for candidate, meanings in _candidates():
        if abs(len(candidate) - len(word)) > limit:
            continue
        distance = _distance(word, candidate, limit)
        if distance > limit or distance > best:
            continue
        if distance < best:
            best, nearest = distance, []
        nearest.append((candidate, meanings))
    return tuple(nearest)


def _choose(word: str, nearest: list[tuple[str, frozenset[str] | None]]) -> str:
    choice = min(nearest, key=lambda item: (abs(len(item[0]) - len(word)), item[0]))[0]
    if len(word) == _MIN_LENGTH and choice[0] != word[0]:
        return word
    return choice


_INFLECTIONS = ("s", "es", "d", "ed", "ing", "er", "ly", "y")


def _is_inflection_of_vocabulary(word: str, vocabulary) -> bool:
    """"flares", "flared", "aching" are real forms of known words, not typos.

    Without this, "flares" would be "corrected" to "flare" and change the
    meaning (a tendonitis hint) of an otherwise correctly spelt note.
    """
    for suffix in _INFLECTIONS:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            stem = word[: -len(suffix)]
            if suffix == "d" and not stem.endswith("e"):
                continue  # "flared" is real; "pulld" is a typo of "pulled"
            # Only "-ing"/"-ed" drop a final e ("aching" <- "ache"); "rotater"
            # is a typo of "rotator", not a form of "rotate".
            silent_e = suffix in ("ing", "ed") and stem + "e" in vocabulary
            if stem in vocabulary or silent_e or stem in _protected_words():
                return True
    return False


@lru_cache(maxsize=8192)
def correct_word(word: str, previous: str = "", following: str = "") -> str:
    """Return the injury-vocabulary spelling of ``word``, or ``word`` unchanged.

    ``previous``/``following`` are the neighbouring words. They only break a
    tie: "rotater cuff" -> "rotator" because "rotator cuff" is a known phrase.
    """
    if len(word) < _MIN_LENGTH or not word.isalpha() or word in _protected_words():
        return word
    vocabulary = _vocabulary()
    if word in vocabulary:
        return word
    if _is_inflection_of_vocabulary(word, vocabulary):
        return word
    collapsed = _collapse_repeats(word)
    for squeezed in (collapsed, re.sub(r"(.)\1+", r"\1", word)):
        if squeezed != word and squeezed in vocabulary:
            return squeezed
    word_nearest = list(_nearest(collapsed))
    if not word_nearest:
        return word
    meanings = {meanings for _, meanings in word_nearest}
    if None not in meanings and len(meanings) == 1:
        return _choose(word, word_nearest)
    # Ambiguous or competing with a common word: accept a candidate only when
    # the neighbouring word makes it part of a known injury phrase.
    bigrams = _phrase_bigrams()
    in_phrase = [(candidate, meaning) for candidate, meaning in word_nearest
                 if meaning is not None and ((previous, candidate) in bigrams or (candidate, following) in bigrams)]
    if in_phrase and len({meaning for _, meaning in in_phrase}) == 1:
        return _choose(word, in_phrase)
    # After "my"/"left"/"right"/"both" the word names a body part:
    # "left angkle" -> ankle even though "angle" is also one edit away.
    if previous in _BODY_PART_LEADERS:
        anatomy = [(candidate, meaning) for candidate, meaning in word_nearest
                   if meaning is not None and all(item.startswith("location:") for item in meaning)]
        if anatomy and len({meaning for _, meaning in anatomy}) == 1:
            return _choose(word, anatomy)
    # Missing a red flag is worse than over-asking: when the only alternatives
    # are vocabulary and exactly one of them is a triage term (e.g.
    # "concusion" -> concussion vs contusion), prefer the triage term.
    if None not in meanings:
        triage = [(candidate, meaning) for candidate, meaning in word_nearest
                  if any(item.startswith("triage:") for item in meaning)]
        if triage and len({meaning for _, meaning in triage}) == 1:
            return _choose(word, triage)
    return word


def correct_injury_spelling(text: str) -> str:
    """Correct misspelt injury vocabulary in ``text`` (lowercased words only).

    Run this before negation removal so "no shoudler pain" is still negated.
    Text without recognisable typos is returned unchanged (same object).
    """
    if not text:
        return text
    lowered = text.lower()
    words = _WORD.findall(lowered)
    if not words:
        return text
    position = iter(range(len(words)))

    def replace(match: re.Match[str]) -> str:
        index = next(position)
        previous = words[index - 1] if index else ""
        following = words[index + 1] if index + 1 < len(words) else ""
        return correct_word(match[0], previous, following)

    corrected = _WORD.sub(replace, lowered)
    return text if corrected == lowered else corrected
