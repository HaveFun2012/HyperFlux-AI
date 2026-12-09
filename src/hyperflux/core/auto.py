"""Auto: picks a HyperFlux model for each message, from what the message looks like.

Order: sound attached -> Apex 2; code -> Cipher 1; needs deep thinking -> Horizon 1; a quick question ->
Flash 1; anything else -> Apex 2. Keep in step with pickModel in HyperFlux Web.html.
"""

import re

from hyperflux.core.prompts import is_thinking_exempt, wants_reality_check

_CODE = re.compile(
    r"```|`[^`\n]+`|=>|\b\w+\(\)|(?<!\w)(?:c\+\+|c#)(?!\w)|"
    r"\b(?:traceback|stack ?trace|python|javascript|typescript|java|kotlin|swift|rust|golang|php|ruby|sql|"
    r"html|css|powershell|bash|regex|json|yaml|npm|pip|git|github|compiler?|compil(?:e|ing)|debug\w*|bugs?|"
    r"refactor\w*|unit tests?|code|coding|script|syntax|array|api)\b|"
    r"\b(?:def|class|function|import|return|const|let|var|async|await|lambda|struct|interface)\s+\w|"
    r"\w\.(?:py|js|ts|tsx|jsx|java|cs|cpp|go|rs|rb|php|html|css|json|ya?ml|sql|ps1|bat|sh)\b",
    re.IGNORECASE,
)
_ERROR_NAME = re.compile(r"\b[A-Z]\w*(?:Error|Exception)\b")  # TypeError, NullPointerException
_FILE_MENTION = re.compile(r"(?<!\S)@\S")
_DEEP = re.compile(
    r"\b(?:prove|proof|step[- ]by[- ]step|in depth|in detail|thoroughly|analy[sz]e|analysis|trade-?offs?|"
    r"pros and cons|strategy|derive|derivation|integral|derivative|optimi[sz]e|puzzle|riddle)\b",
    re.IGNORECASE,
)
_QUICK_START = re.compile(
    r"^(?:what|who|when|where|which|define|translate|spell|how (?:many|much|old|tall|far|long)|"
    r"is|are|does|do|can)\b",
    re.IGNORECASE,
)
_NEEDS_REASONS = re.compile(r"\b(?:why|explain|how (?:do|does|can|should|would|to))\b", re.IGNORECASE)
LONG_MESSAGE = 600  # characters: a long message that isn't code gets Horizon 1


def looks_like_code(text):
    text = str(text)
    return bool(_CODE.search(text) or _ERROR_NAME.search(text) or _FILE_MENTION.search(text))


def pick_model(text, has_sound=False):
    """(model id, short reason) for one message."""
    text = str(text or "").strip()
    if has_sound:
        return "apex2", "sound attached"
    if looks_like_code(text):
        return "cipher", "looks like code"
    if _DEEP.search(text) or wants_reality_check(text) or len(text) > LONG_MESSAGE:
        return "horizon", "needs deep thinking"
    if is_thinking_exempt(text) or (
        len(text.split()) <= 8 and _QUICK_START.match(text) and not _NEEDS_REASONS.search(text)
    ):
        return "flash", "quick question"
    return "apex2", "everyday question"
