"""User-facing catalogue cleanup: cities, crawler notes, and internal JD remarks."""
import re
import unicodedata

_CITY_SUFFIX_RE = re.compile(r"(?:特别行政区|壮族自治区|回族自治区|维吾尔自治区|自治区|[市省])$")
_PAREN_RE = re.compile(r"[（(][^）)]*[）)]")
_ADDRESS_HINT = re.compile(r"(?:路|街|道|巷|号|座|楼|室|园|厦|栋|单元)")
_DISTRICT_TAIL = re.compile(r"(?:新区|开发区|高新区|区|县|旗)$")

CITY_ALIASES = {
    "中国香港": "香港",
    "香港特别行政区": "香港",
    "香港特区": "香港",
    "hong kong": "香港",
    "hongkong": "香港",
    "hk": "香港",
    "中国澳门": "澳门",
    "澳门特别行政区": "澳门",
    "macau": "澳门",
    "macao": "澳门",
    "india": "印度",
    "bengaluru": "班加罗尔",
    "bangalore": "班加罗尔",
    "philippines": "菲律宾",
    "metro manila": "马尼拉",
    "makati": "马尼拉",
    "united states": "美国",
    "usa": "美国",
    "california": "美国",
    "san francisco": "旧金山",
    "foster city": "福斯特城",
    "singapore": "新加坡",
}

# Longer names first so “哈尔滨” wins over a shorter prefix.
KNOWN_CITIES = tuple(sorted({
    "北京", "上海", "天津", "重庆", "石家庄", "沧州", "燕郊", "张家口", "保定", "太原",
    "沈阳", "大连", "长春", "哈尔滨", "南京", "苏州", "无锡", "盐城", "常州", "南通",
    "连云港", "扬州", "杭州", "宁波", "嘉兴", "绍兴", "海宁", "义乌", "湖州", "合肥",
    "滁州", "福州", "厦门", "南昌", "抚州", "九江", "赣州", "济南", "青岛", "威海",
    "日照", "东营", "临沂", "菏泽", "郑州", "武汉", "咸宁", "黄石", "荆门", "天门",
    "襄阳", "长沙", "广州", "深圳", "珠海", "惠州", "东莞", "中山", "江门", "梅州",
    "佛山", "南宁", "海口", "三亚", "成都", "贵阳", "昆明", "拉萨", "西安", "咸阳",
    "兰州", "平凉", "金昌", "白银", "西宁", "银川", "固原", "乌鲁木齐", "哈密",
    "呼和浩特", "赤峰", "香港", "澳门", "台北", "印度", "班加罗尔", "菲律宾", "马尼拉",
    "美国", "旧金山", "福斯特城", "新加坡", "全国",
}, key=len, reverse=True))

INTERNAL_NOTE_MARKERS = (
    "官方学历字段", "官方招聘公开 JSON API", "application_url", "unverified",
    "Scrapling", "scrapling", "application_url保留null", "application_url 保留 null",
    "Moka 公开 API", "Moka公开API", "正式导入前需人工确认", "保守降级为 unverified",
    "保守降级", "status=open", "巡检源链接暂不可达", "重新读取官方", "Status=1",
    "用户于2026-", "系统未独立复核", "系统未逐条核实", "原记录：", "要求标记为open",
)
_LEADING_PUNCT = re.compile(r"^[\s:：;；,，]+")
_EDU_PREFIX = re.compile(r"^官方(?:结构化学历|学历字段)\s*[:：]\s*")

PUBLIC_NOTE = {
    "open": "已根据公开招聘信息核验，投递前请以招聘方页面为准。",
    "unverified": "投递状态待核验，仅供匹配参考。",
    "closed": "招聘已结束。",
}


def normalize_city(city: str) -> str:
    text = unicodedata.normalize("NFKC", city or "").strip()
    if not text:
        return ""
    text = _PAREN_RE.sub("", text).strip()
    text = text.rstrip("等").strip(" /／、,，;；|")
    alias = CITY_ALIASES.get(text) or CITY_ALIASES.get(text.casefold())
    if alias:
        return alias
    stripped = _CITY_SUFFIX_RE.sub("", text).strip() or text
    alias = CITY_ALIASES.get(stripped) or CITY_ALIASES.get(stripped.casefold())
    if alias:
        return alias
    for known in KNOWN_CITIES:
        if stripped == known or stripped.startswith(known) or text.startswith(known):
            return known
    if "香港" in text:
        return "香港"
    if "澳门" in text:
        return "澳门"
    if _ADDRESS_HINT.search(text) or _DISTRICT_TAIL.search(stripped):
        for known in KNOWN_CITIES:
            if known in text:
                return known
        return ""
    return stripped


def normalize_cities(cities) -> list[str]:
    seen = []
    for city in cities or []:
        for part in re.split(r"[/／、,，;；|]", str(city)):
            value = normalize_city(part)
            if value and value not in seen:
                seen.append(value)
    return seen or ["地点未注明"]


def _looks_internal(text: str) -> bool:
    return any(marker in (text or "") for marker in INTERNAL_NOTE_MARKERS)


def sanitize_verification_note(note: str, status: str | None = None) -> str:
    text = (note or "").strip()
    if not text or _looks_internal(text):
        return PUBLIC_NOTE.get(status or "", "招聘信息来自公开来源，请以招聘方最新说明为准。")
    return text


def sanitize_jd_text(text: str) -> str:
    lines = []
    for line in (text or "").splitlines():
        if _looks_internal(line):
            continue
        cleaned = _LEADING_PUNCT.sub("", line).rstrip()
        if re.fullmatch(r"(?:[0-9]+|[一二三四五六七八九十]+)[.、．]", cleaned):
            continue
        lines.append(cleaned)
    cleaned = "\n".join(lines).strip()
    cleaned = _LEADING_PUNCT.sub("", cleaned)
    if not text:
        return text
    if cleaned != text.strip() and len(cleaned) < 30 <= len(text):
        return (cleaned + "\n岗位公开说明有限，请在申请前向招聘方核实具体职责、任职要求及招聘状态。").strip()
    return cleaned


def sanitize_education_requirement(text: str) -> str:
    value = _EDU_PREFIX.sub("", (text or "").strip())
    value = _LEADING_PUNCT.sub("", value).strip()
    return value or (text or "").strip()


def sanitize_job_dict(job: dict) -> dict:
    data = dict(job)
    data["cities"] = normalize_cities(data.get("cities") or [])
    data["verification_note"] = sanitize_verification_note(
        data.get("verification_note") or "", data.get("application_status"))
    data["jd_text"] = sanitize_jd_text(data.get("jd_text") or "")
    if "education_requirement" in data:
        data["education_requirement"] = sanitize_education_requirement(data.get("education_requirement") or "")
    return data
