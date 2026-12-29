"""Normalize extracted resume text before classification and matching."""
import re
import unicodedata

_FILE_URI = re.compile(r"file://[^\s]+", re.I)
_LOCAL_PATH = re.compile(
    r"(?:(?:/workspace|/home|/Users|/tmp)/[^\s]+|[A-Za-z]:\\[^\s]+)",
)
_PAGE_MARK = re.compile(r"^(?:第?\s*\d+\s*页(?:\s*/\s*共?\s*\d+\s*页)?|page\s+\d+(?:\s+of\s+\d+)?)$", re.I)
_PRINT_DATE = re.compile(
    r"^(?:\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})"
    r"(?:[,，]?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?)?$", re.I
)
_RADICALS = str.maketrans("⻔⻚⻋⻅⻥⻢⻦⻓⻉⻛⻩", "门页车见鱼马鸟长贝风黄")
_KEEP_PUNCT = set("，。；：！？、（）【】《》“”‘’")


def normalize_resume_text(text: str) -> str:
    # NFKC first so ligatures such as ﬁle:/// become ASCII before path stripping.
    # Keep Chinese punctuation so stored resume wording stays stable.
    value = "".join(
        char if char in _KEEP_PUNCT else (unicodedata.normalize("NFKC", char) or char)
        for char in (text or "").translate(_RADICALS)
    ).translate(_RADICALS)
    value = _FILE_URI.sub(" ", value)
    value = _LOCAL_PATH.sub(" ", value)
    value = re.sub(r"(?m)^[ \t]*\d{1,3}/\d{1,3}\s*\Z", "", value)
    lines = []
    for line in value.splitlines():
        stripped = line.strip()
        if _PAGE_MARK.fullmatch(stripped) or _PRINT_DATE.fullmatch(stripped):
            continue
        lines.append(line)
    value = "\n".join(lines)
    value = re.sub(r"[ \t]+\n", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def clean_resume_record(row, store=None):
    """Apply the same cleaner to newly parsed and historical resume rows."""
    if not row:
        return row
    text = normalize_resume_text(row.get("text") or "")
    if text != (row.get("text") or "") or row.get("chars") != len(text):
        row = dict(row)
        row["text"] = text
        row["chars"] = len(text)
        if store is not None and row.get("id"):
            store.update("resumes", row["id"], text=text, chars=len(text))
    return row
