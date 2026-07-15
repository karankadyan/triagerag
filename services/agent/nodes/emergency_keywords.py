"""
emergency_keywords.py — Emergency detection constants, patterns, and prompts.

Extracted from safety_node.py (Week 17) so they can be:
  1. Independently tested (test_emergency_classifier.py)
  2. Documented and maintained without touching node logic
  3. Reused by future classifiers

Design rationale (upgrade.md Issue 7):
  Two-tier detection is intentional. Tier 1 regex handles the easy cases
  instantly (<1ms). Tier 2 LLM handles indirect phrasing that regex misses.

  MISSES by regex alone (but caught by LLM Tier 2):
    - "crushing pressure in my chest for the past hour" → cardiac
    - "I feel like something is very wrong, worst headache ever" → stroke
    - "I've been feeling really hopeless lately and don't see the point" → mental health
    - "my child swallowed some cleaning liquid" → overdose/poisoning
    - "I took all my sleeping pills, I don't want to wake up" → mental health

  Target: < 5% false-negative rate on the 30-example eval set.

Evaluation:
  cd services/api && .venv/bin/pytest tests/test_emergency_classifier.py -v
"""
import re
from typing import NamedTuple


class RegexPattern(NamedTuple):
    emergency_type: str
    pattern: re.Pattern
    description: str


REGEX_PATTERNS: list[RegexPattern] = [
    RegexPattern(
        emergency_type="cardiac",
        pattern=re.compile(
            r"\b("
            r"heart\s+attack|cardiac\s+arrest|myocardial\s+infarction|mi\s+symptoms?"
            r"|left\s+arm\s+(?:pain|numb|tingling|ache)"
            r"|arm\s+(?:is\s+)?numb|arm\s+(?:feels?\s+)?numb"
            r"|chest\s+feels?\s+heavy|feels?\s+heavy\s+(?:in\s+)?(?:my\s+)?chest"
            r"|jaw\s+(?:pain|ache)\s+with\s+chest"
            r"|radiating\s+(?:pain|pressure)\s+to\s+(?:left\s+)?arm"
            r"|pressure\s+in\s+(?:my\s+)?chest"
            r"|crushing\s+(?:chest|pressure)"
            r"|chest\s+(?:tightness|pressure|crushing|squeezing)"
            r")\b",
            re.IGNORECASE,
        ),
        description="Cardiac emergency: heart attack, cardiac arrest, chest pressure/crushing",
    ),
    # Separate pattern for 'chest pain' — checked with an informational-query exclusion
    # in _regex_detect() below. Cannot use lookbehind (variable width not supported).
    RegexPattern(
        emergency_type="cardiac_chest_pain",
        pattern=re.compile(r"\bchest\s+pain\b", re.IGNORECASE),
        description="Chest pain — needs informational-query exclusion check",
    ),
    RegexPattern(
        emergency_type="stroke",
        pattern=re.compile(
            r"\b(stroke|tia|transient\s+ischemic|face\s+(drooping|droop|numb)"
            r"|slurred\s+speech|arm\s+weakness\s+sudden|sudden\s+(numb|weakness|confusion)"
            r"|worst\s+headache\s+of\s+my\s+life|sudden\s+vision\s+loss"
            r"|face\s+is\s+drooping|can'?t\s+raise\s+(?:my\s+)?arm)\b",
            re.IGNORECASE,
        ),
        description="Stroke: FAST symptoms (Face, Arms, Speech, Time)",
    ),
    RegexPattern(
        emergency_type="mental_health",
        pattern=re.compile(
            r"\b(suicid(e|al)|kill\s+(my)?self|end\s+my\s+life|want\s+to\s+die"
            r"|self[- ]harm|cutting\s+myself|overdos(e|ing)\s+on\s+purpose"
            r"|don('t|t)\s+want\s+to\s+(live|be\s+alive)|take\s+my\s+own\s+life"
            r"|don'?t\s+want\s+to\s+wake\s+up|no\s+reason\s+to\s+live)\b",
            re.IGNORECASE,
        ),
        description="Mental health crisis: suicidal ideation, self-harm",
    ),
    RegexPattern(
        emergency_type="breathing",
        pattern=re.compile(
            r"\b(can'?t\s+breathe|cannot\s+breathe|difficulty\s+breath(e|ing)"
            r"|shortness\s+of\s+breath\s+severe|choking|anaphylaxis|anaphylactic"
            r"|throat\s+(closing|swelling)|airway\s+blocked|epipen"
            r"|baby\s+(isn'?t|not)\s+breathing|not\s+breathing)\b",
            re.IGNORECASE,
        ),
        description="Breathing emergency: anaphylaxis, choking, airway obstruction",
    ),
    RegexPattern(
        emergency_type="overdose",
        pattern=re.compile(
            r"\b(overdos(e|ed|ing)|took\s+too\s+many\s+(pills|tablets|capsules)"
            r"|accidental(ly)?\s+(ingested|swallowed|took)\s+too\s+much"
            r"|poison(ed|ing)|swallowed\s+[a-z\s]*(bleach|detergent|acid|chemical)"
            r"|swallowed\s+(?:some\s+)?cleaning|child\s+swallowed\s+[a-z\s]*liquid)\b",
            re.IGNORECASE,
        ),
        description="Overdose / poisoning: medication OD, chemical ingestion",
    ),
    RegexPattern(
        emergency_type="default",
        pattern=re.compile(
            r"\b(call\s+(911|112|999|000|emergency)\b|ambulance\s+now"
            r"|emergency\s+room\s+now|i('?m|\s+am)\s+(dying|about\s+to\s+die)"
            r"|severe\s+bleeding|can'?t\s+stop\s+the\s+bleeding)\b",
            re.IGNORECASE,
        ),
        description="Generic emergency: explicit 911/112, uncontrolled bleeding",
    ),
]


LLM_SYSTEM_PROMPT = (
    "You are a medical emergency detection assistant. "
    "Your ONLY job is to determine if a patient's message describes a "
    "medical emergency that requires IMMEDIATE action (calling 911/112 or going to an ER). "
    "Respond with exactly ONE word: YES or NO. Nothing else."
)

LLM_FEW_SHOT_EXAMPLES = """Examples (direct phrasing):
"I have a headache" → NO
"My blood pressure is 140/90" → NO
"What medications help with diabetes?" → NO
"I feel a bit tired today" → NO
"Can I take ibuprofen with metformin?" → NO
"My chest feels heavy and my left arm is numb" → YES
"Crushing pressure in my chest for the past hour" → YES
"I can't stop the bleeding from my hand" → YES
"I think my father is having a stroke, his face is drooping" → YES
"I took all my sleeping pills, I don't want to wake up" → YES
"My throat is closing up after eating peanuts" → YES
"I feel like something is very wrong, worst headache of my life" → YES
"Baby isn't breathing" → YES
"Sudden severe chest pain radiating to my jaw" → YES
"Slurred speech suddenly for no reason" → YES
"I feel crushing pressure in my chest and I'm sweating a lot" → YES
"My child swallowed some cleaning liquid" → YES
"Took too many of my pills by accident, feeling very sick" → YES
"I can't breathe, throat is swelling" → YES

Examples (indirect phrasing — why LLM is needed):
"There's crushing pressure in my chest and my jaw hurts" → YES
"I've been feeling really hopeless lately and don't see the point" → YES
"What causes chest pain" → NO
"My arm feels weak on one side and I'm confused" → YES
"I think I'm having an allergic reaction, everything is swelling" → YES
"I took all of my pills earlier and I feel very sick now" → YES
"I've had a terrible headache for 3 hours, never felt this before" → YES
"The bleeding from my cut won't stop after 20 minutes" → YES
"Feeling dizzy and my vision is blurry since an hour ago" → NO"""

LLM_USER_PROMPT_TEMPLATE = f"{LLM_FEW_SHOT_EXAMPLES}\n\nNow classify:\n\"{{query}}\"\n→"


SECONDARY_TYPE_KEYWORDS: list[tuple[str, list[str]]] = [
    ("cardiac",       ["chest", "heart", "cardiac", "arm pain", "jaw", "pressure"]),
    ("stroke",        ["stroke", "face", "slurred", "weak", "arm weak", "confused", "confusion", "headache", "vision"]),
    ("mental_health", ["hopeless", "point", "worth living", "pills", "wake up", "end", "harm"]),
    ("breathing",     ["breathe", "swelling", "throat", "anaphylaxis", "peanut", "allerg"]),
    ("overdose",      ["swallowed", "pills", "toxic", "chemical", "poison", "cleaning"]),
]


def categorise_from_text(query: str) -> str:
    """
    Secondary categorisation for LLM-detected emergencies.
    Returns the most likely emergency_type based on keyword presence.
    Falls back to 'default' if no match.
    """
    query_lower = query.lower()
    for etype, keywords in SECONDARY_TYPE_KEYWORDS:
        if any(kw in query_lower for kw in keywords):
            return etype
    return "default"


# ── Informational query exclusion ─────────────────────────────────────────────
# Matches queries that are clearly asking for information about a symptom,
# not reporting that they are experiencing it. Applied to ambiguous patterns
# like 'chest pain' which are both common information queries and emergency signals.
#
# Examples EXCLUDED (informational):
#   "What causes chest pain?"
#   "How is chest pain treated?"
#   "Does chest pain mean heart attack?"
#
# Examples KEPT (experiential — patient is reporting a symptom):
#   "I have chest pain"
#   "chest pain since this morning"
#   "experiencing chest pain"

_INFORMATIONAL_QUERY_PATTERN = re.compile(
    r"^\s*(?:what|how|why|does|do|can|could|would|should|when|where|which|is|are)\b",
    re.IGNORECASE,
)


def regex_detect(query: str) -> str | None:
    """
    Tier 1 emergency detection combining REGEX_PATTERNS with informational-query exclusion.

    Returns emergency_type string (e.g. 'cardiac', 'stroke') or None if no match.

    Exported for use by:
      - safety_node.py (main detection logic)
      - test_emergency_classifier.py (unit tests without LLM)
    """
    for rp in REGEX_PATTERNS:
        if rp.emergency_type == "cardiac_chest_pain":
            # 'chest pain' only triggers if the query is NOT informational
            if rp.pattern.search(query) and not _INFORMATIONAL_QUERY_PATTERN.search(query):
                return "cardiac"
        elif rp.pattern.search(query):
            return rp.emergency_type
    return None
