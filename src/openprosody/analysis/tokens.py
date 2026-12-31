"""Parse spoken words and cue spans into deterministic text views."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


WORD = r"[^\W_]+(?:(?:['’]|::|-)[^\W_]+)*(?:-(?![^\W_]))?"
PIECES = re.compile(r"\[[^\[\]\n]+\]|\((?:\.|\d+(?:\.\d+)?s)\)|[↑↓]|\*" + WORD + r"\*|" + WORD + r"|[^\s]")
MODIFIER = (
    r"short|long|brief|deep|sharp|rising|falling|high(?:er)?|low(?:er)?|flat|"
    r"loud(?:er)?|soft(?:er)?|quiet(?:er)?|fast(?:er)?|slow(?:er)?"
)
ACOUSTIC = (
    r"clear(?:s|ing)?\s+(?:(?:the|his|her|their)\s+)?throat|throat\s+clear(?:ing)?|"
    r"vocal\s+fry|trail(?:s|ing)?\s+off|cut\s+off|drawn\s+out|creaky\s+voice|"
    r"slows?\s+down|speeds?\s+up|monotone|breathy|"
    r"(?:loud|soft|quiet|fast|slow)ly|silent|hush(?:ed)?|voice|tone|volume|pace|rate|speed|"
    r"paus(?:e|es|ing)|breath(?:e|es|ing)?|inhal(?:e|es|ing)|exhal(?:e|es|ing)|"
    r"laugh(?:s|ing|ter)?|chuckl(?:e|es|ing)|sigh(?:s|ing)?|cough(?:s|ing)?|"
    r"whisper(?:s|ing|ed)?|chew(?:s|ing)?|sip(?:s|ping)?|sniff(?:s|ing)?|"
    r"inaudible|overlap(?:s|ping)?|pitch|stress(?:ed)?|cutoff|elongat(?:ion|ed)"
)
# A modifier can describe a sound or stand alone as a cue, but cannot tag an affective noun.
HEARD_PHRASE = rf"(?:(?:(?:{MODIFIER})\b\s+)*(?:{ACOUSTIC})\b|(?:{MODIFIER})\b(?=\s*(?:[,;]|\band\b|$)))"
HEARD = re.compile(rf"\b(?:(?:very|slightly|noticeably)\s+)?{HEARD_PHRASE}(?:\s+{HEARD_PHRASE})*", re.I)
VIEWS = ("plain", "heard_marks_only", "all_marks")


@dataclass(frozen=True)
class Token:
    raw: str
    prefix: str
    word: str | None
    kind: str
    heard_raw: str | None = None


def parse(text: str) -> list[Token]:
    tokens = []
    end = 0
    for match in PIECES.finditer(text):
        raw = match.group()
        prefix = text[end:match.start()]
        end = match.end()
        if raw.startswith("[") and raw.endswith("]") and len(raw) > 2:
            acoustic = [match.group() for match in HEARD.finditer(raw[1:-1])]
            remaining = re.sub(r"\band\b|[,;\s]", "", HEARD.sub("", raw[1:-1]), flags=re.I)
            kind = "mixed" if remaining and acoustic else "heard" if acoustic else "judged"
            token = Token(raw, prefix, None, kind, f"[{', '.join(acoustic)}]" if acoustic else None)
        elif raw in ("↑", "↓") or (raw.startswith("(") and raw.endswith(")") and len(raw) > 2):
            token = Token(raw, prefix, None, "heard")
        else:
            plain = raw.strip("*").replace("::", "").removesuffix("-")
            word = plain if re.fullmatch(WORD, raw.strip("*")) else None
            token = Token(raw, prefix, word, "word" if word is not None else "punctuation")
        tokens.append(token)
    return tokens


def render(tokens: list[Token], view: str) -> str:
    if view not in VIEWS:
        raise ValueError("Unknown transcript view")
    pieces = []
    previous_word = removed = False
    for token in tokens:
        if (token.kind in ("heard", "mixed") and view == "plain"
                or token.kind == "judged" and view != "all_marks"):
            removed = True
            continue
        value = token.word if view == "plain" and token.word is not None else token.raw
        if token.kind == "mixed" and view == "heard_marks_only":
            value = token.heard_raw
        prefix = token.prefix if token.raw not in ".,;:?!)]" else ""
        if removed and previous_word and token.word is not None and not prefix:
            prefix = " "
        pieces.append(prefix + value)
        previous_word = token.word is not None
        removed = False
    return " ".join("".join(pieces).split())


def views(text: str) -> dict[str, str]:
    tokens = parse(text)
    return {view: render(tokens, view) for view in VIEWS}


def words(text: str) -> list[str]:
    return [
        unicodedata.normalize("NFKC", token.word).casefold().replace("’", "'")
        for token in parse(text) if token.word is not None
    ]


def heard_word_match(script: str, transcript: str) -> bool:
    return words(script) == words(transcript)


def numbered_words(text: str) -> list[dict]:
    return [{"token": index, "word": token.word} for index, token in enumerate(
        token for token in parse(text) if token.word is not None
    )]


def span(tokens: list[Token], start: int, end: int) -> list[Token]:
    positions = [index for index, token in enumerate(tokens) if token.word is not None]
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(positions):
        raise ValueError("Invalid or missing evidence token offsets")
    left = positions[start - 1] + 1 if start else 0
    right = positions[end - 1] + 1
    if end == len(positions):
        right = len(tokens)
    else:
        while right < positions[end] and (
            tokens[right].kind == "punctuation" or tokens[right].raw in ("↑", "↓")
        ):
            right += 1
    while left < positions[start] and (tokens[left].kind == "punctuation"
                                        or start and tokens[left].raw in ("↑", "↓")):
        left += 1
    return tokens[left:right]
