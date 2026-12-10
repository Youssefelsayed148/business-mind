"""Pure comment matching and DM rendering (no database, no network).

Ported from Many `utils/normalization.py`, `utils/templates.py`, `services/campaign_matcher.py`
(`keyword_matches`, `find_matching_keyword`) and the overlap rule of
`routes_org_automations._related`. Shared by every platform: Facebook (D4a) and Instagram (D5b).
"""

import re
from collections.abc import Iterable, Mapping

_EMOJI_PATTERN = re.compile(
    "["
    "\U0001f600-\U0001f64f"  # emoticons
    "\U0001f300-\U0001f5ff"  # symbols & pictographs
    "\U0001f680-\U0001f6ff"  # transport & map symbols
    "\U0001f1e0-\U0001f1ff"  # flags
    "\U00002702-\U000027b0"
    "\U000024c2-\U0001f251"
    "\U0001f900-\U0001f9ff"  # supplemental symbols
    "\U0001fa00-\U0001fa6f"
    "\U0001fa70-\U0001faff"
    "\U00002600-\U000026ff"  # misc symbols
    "\U00002500-\U00002bef"  # cjk
    "]+",
    flags=re.UNICODE,
)
_TASHKEEL = re.compile(r"[ً-ٰٟـ]")


def _strip_emojis(text: str) -> str:
    return _EMOJI_PATTERN.sub("", text)


def _normalize_arabic(text: str) -> str:
    text = _TASHKEEL.sub("", _strip_emojis(text))
    for variant in ("أ", "إ", "آ"):  # alef variants -> bare alef
        text = text.replace(variant, "ا")
    text = text.replace("ة", "ه")  # teh marbuta -> heh
    text = text.replace("ى", "ي")  # alef maksura -> yeh
    return " ".join(text.split()).strip()


def _normalize_english(text: str) -> str:
    text = _strip_emojis(text).lower().strip(".,!?;:\"'()[]{}")
    return " ".join(text.split()).strip()


def normalize_comment(text: str) -> str:
    """Normalize a comment or keyword by its main script (Many's rule, unchanged)."""
    text = (text or "").strip()
    if not text:
        return ""
    arabic = sum(1 for c in text if "؀" <= c <= "ۿ")
    letters = sum(1 for c in text if c.isalpha())
    if letters > 0 and arabic / letters > 0.5:
        return _normalize_arabic(text)
    return _normalize_english(text)


def keyword_matches(comment_text: str, keyword: str, match_type: str) -> bool:
    comment = normalize_comment(comment_text)
    word = normalize_comment(keyword)
    if not comment or not word:
        return False
    if match_type == "exact":
        return comment == word
    if match_type == "starts_with":
        return comment.startswith(word)
    return word in comment


def find_matching_keyword(
    comment_text: str, normalized_keywords: Iterable[str], match_type: str
) -> str | None:
    for keyword in normalized_keywords:
        if keyword_matches(comment_text, keyword, match_type):
            return keyword
    return None


def post_matches(target_scope: str, target_post_id: str | None, post_id: str | None) -> bool:
    """A specific-post automation only answers comments on that post."""
    if target_scope != "specific_post":
        return True
    return bool(target_post_id) and bool(post_id) and target_post_id == post_id


# --- DM template --------------------------------------------------------------------------

ALLOWED_VARIABLES = frozenset({"username", "campaign_name", "keyword", "link", "media_url"})
_VARIABLE_PATTERN = re.compile(r"\{\{\s*(\w+)\s*\}\}|\{(\w+)\}")
_FALLBACKS = {"username": "there", "link": "", "media_url": "", "keyword": "", "campaign_name": ""}
MAX_MESSAGE_LENGTH = 1000


def template_variables(template: str) -> set[str]:
    return {m.group(1) or m.group(2) for m in _VARIABLE_PATTERN.finditer(template)}


def validate_template(template: str) -> None:
    unknown = template_variables(template) - ALLOWED_VARIABLES
    if unknown:
        raise ValueError(f"Unknown template variables: {', '.join(sorted(unknown))}")


def render_template(template: str, context: Mapping[str, object]) -> str:
    validate_template(template)

    def _replace(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        if name in context:
            return str(context[name])
        return _FALLBACKS.get(name, "")

    result = _VARIABLE_PATTERN.sub(_replace, template).strip()
    if not result:
        raise ValueError("Rendered message cannot be empty")
    if len(result) > MAX_MESSAGE_LENGTH:
        raise ValueError(f"Rendered message exceeds {MAX_MESSAGE_LENGTH} characters")
    return result


# --- overlap between two automations ----------------------------------------------------------


def keywords_overlap(a: str, b: str, type_a: str, type_b: str) -> bool:
    """True when one comment could match keyword `a` of one automation and `b` of another."""
    if a == b:
        return True
    if type_a == "exact" and type_b == "exact":
        return False
    if type_a == "exact":
        return (b in a) if type_b == "contains" else a.startswith(b)
    if type_b == "exact":
        return (a in b) if type_a == "contains" else b.startswith(a)
    return a in b or b in a
