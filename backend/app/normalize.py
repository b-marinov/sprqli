"""Normalization of Bulgarian address text for fuzzy matching.

Provider announcements list affected areas as free text
("ул. „Иван Вазов“, кв. Тракия, бул. Христо Ботев №1-15"). To match a
user-entered street/quarter against that text we normalize both sides:
lowercase, unify quotes, expand common abbreviations, drop punctuation.
"""

import re

# Abbreviation -> canonical word. Matched case-insensitively, with the dot,
# so plain words like "село" in running text are untouched.
_ABBREVIATIONS = {
    r"ул\.": "улица",
    r"бул\.": "булевард",
    r"кв\.": "квартал",
    r"ж\.\s*к\.": "жк",
    r"жк\.": "жк",
    r"гр\.": "град",
    r"с\.": "село",
    r"общ\.": "община",
    r"обл\.": "област",
    r"бл\.": "блок",
    r"пл\.": "площад",
}

# Words that carry no identity: users may type "ул. Иван Вазов" while the
# announcement says "улица „Иван Вазов“" — after expansion both contain
# "улица", but a bare "Иван Вазов" query must also match.
TYPE_WORDS = {"улица", "булевард", "квартал", "жк", "град", "село", "блок", "площад"}

_QUOTES_RE = re.compile(r"[„“”\"'«»]")
_PUNCT_RE = re.compile(r"[^\w\s-]", re.UNICODE)
_WS_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    s = (text or "").lower().strip()
    s = _QUOTES_RE.sub(" ", s)
    for abbrev, full in _ABBREVIATIONS.items():
        # \b keeps single-letter rules like "с." from eating word-final
        # letters ("адрес." must not become "адре село").
        s = re.sub(r"\b" + abbrev, full + " ", s)
    s = s.replace("-", " ")
    s = _PUNCT_RE.sub(" ", s)
    s = _WS_RE.sub(" ", s).strip()
    return s


def strip_type_words(normalized: str) -> str:
    """Remove leading/trailing type words ("улица", "квартал"...) from a
    normalized phrase, keeping the identifying core ("иван вазов")."""
    tokens = [t for t in normalized.split(" ") if t]
    while tokens and tokens[0] in TYPE_WORDS:
        tokens.pop(0)
    while tokens and tokens[-1] in TYPE_WORDS:
        tokens.pop()
    return " ".join(tokens)
