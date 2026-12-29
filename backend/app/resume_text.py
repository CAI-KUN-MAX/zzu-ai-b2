"""Normalize extracted resume text before classification and matching."""
import re
import unicodedata

_FILE_URI = re.compile(r"file://[^\s]+", re.I)
_LOCAL_PATH = re.compile(
    r"(?:(?:/workspace|/home|/Users|/tmp)/[^\s]+|[A-Za-z]:\\[^\s]+)",
)
_COMPAT_LIGATURES = str.maketrans({
    "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
})


_KEEP_PUNCT = set("，。；：！？、（）【】《》“”‘’")


def _normalize_char(char: str) -> str:
    if char in _KEEP_PUNCT:
        return char
    mapped = unicodedata.normalize("NFKC", char)
    return mapped if mapped else char


def normalize_resume_text(text: str) -> str:
    value = "".join(_normalize_char(char) for char in (text or ""))
    value = value.translate(_COMPAT_LIGATURES)
    value = _FILE_URI.sub(" ", value)
    value = _LOCAL_PATH.sub(" ", value)
    value = re.sub(r"[ \t]+\n", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()
