"""只根据可定位的原文片段组装摘要，不保存模型自由改写的内容。"""

import re
from datetime import date

_MONTH_NUMBER = r"(0?[1-9]|1[0-2])"
_MONTH = rf"(\d{{4}})\s*[年./-]\s*{_MONTH_NUMBER}\s*月?"
_PERIOD = re.compile(rf"{_MONTH}\s*[–—~～至到-]\s*{_MONTH}")
_SAME_YEAR = re.compile(rf"{_MONTH}\s*[–—~～至到-]\s*{_MONTH_NUMBER}\s*月")
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_PII = re.compile(
    r"[\w.+-]+@[\w.-]+\.\w+|(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\d)\d{17}[\dXx](?![0-9A-Za-z])"
)
_FUTURE_RESULT = re.compile(r"目标|计划|预计|拟实现|预期|力争")
_QUALIFIERS = re.compile(r"(?:团队|全组|小组|协助|参与|计划|预计|目标)[^，。；：]{0,6}$")
_OTHER_OWNER = re.compile(r"(?:同学|同事|朋友|他人)(?:曾|实际)?(?:参与|负责|主导|完成|担任)")


class InvalidExperienceFacts(Exception):
    """上游响应无效，不等于读完后确认无经历。"""


def _normalized(text):
    return " ".join(text.split())


def _evidence(text, values):
    if not isinstance(values, list) or not 1 <= len(values) <= 8:
        raise InvalidExperienceFacts
    grounded = []
    for value in values:
        if not isinstance(value, str):
            raise InvalidExperienceFacts
        quote = _normalized(value)
        if 0 < len(quote) <= 1200:
            grounded.extend(
                (quote, text[max(0, match.start() - 20) : match.start()])
                for match in re.finditer(re.escape(quote), text)
            )
    if not grounded:
        raise InvalidExperienceFacts
    return grounded


def _quote(evidence, value, *, preserve_qualifiers=False):
    if not isinstance(value, str):
        raise InvalidExperienceFacts
    value = _normalized(value).strip("，。；、")
    if not value or len(value) > 160 or _PII.search(value):
        return ""
    for span, preceding in evidence:
        for match in re.finditer(re.escape(value), span):
            # 引用从句中开始时，也要核对原文中的「团队」「协助」等限定词。
            prefix = (preceding + span[: match.start()]).rstrip()
            if not preserve_qualifiers or not _QUALIFIERS.search(prefix):
                return value
    return ""


def _quotes(evidence, values, *, preserve_qualifiers=False):
    if not isinstance(values, list):
        raise InvalidExperienceFacts
    return list(
        dict.fromkeys(
            quote
            for value in values[:12]
            if (quote := _quote(evidence, value, preserve_qualifiers=preserve_qualifiers))
        )
    )


def _interval(raw):
    if match := _PERIOD.fullmatch(raw):
        return tuple(map(int, match.groups()))
    if match := _SAME_YEAR.fullmatch(raw):
        year, start, end = map(int, match.groups())
        return year, start, year, end
    return None


def _time_label(dates, conflict):
    if not isinstance(conflict, bool):
        raise InvalidExperienceFacts
    if not dates or conflict:
        return "", (0, 0)
    precise = [_interval(raw) for raw in dates]
    intervals = {interval for interval in precise if interval}
    if len(intervals) == 1 and all(precise):
        start_year, start_month, end_year, end_month = next(iter(intervals))
        elapsed = (end_year - start_year) * 12 + end_month - start_month + 1
        today = date.today()
        if elapsed <= 0 or (end_year, end_month) > (today.year, today.month):
            return "", (0, 0)
        return f"{dates[0]}（约 {elapsed} 个月）", (end_year, end_month)
    if len(dates) != 1:
        return "", (0, 0)
    years = _YEAR.findall(dates[0])
    year = int(years[-1]) if years else 0
    if year > date.today().year:
        return "", (0, 0)
    return dates[0], (year, 0)


def summarize(resume_text, facts):
    """选择至多三段去重且互补的工作或项目经历。"""
    if not isinstance(facts, list) or len(facts) > 40:
        raise InvalidExperienceFacts
    text = _normalized(resume_text)
    choices = {}
    for fact in facts:
        if not isinstance(fact, dict):
            raise InvalidExperienceFacts
        kind = fact.get("kind")
        if kind not in ("work", "project", "uncertain"):
            raise InvalidExperienceFacts
        if kind == "uncertain":
            continue
        evidence = _evidence(text, fact.get("evidence"))
        evidence = [
            (span, preceding)
            for span, preceding in evidence
            if not _OTHER_OWNER.search(re.split(r"[。；：]", preceding)[-1] + span)
        ]
        organization = _quote(evidence, fact.get("organization", ""))
        role = _quote(evidence, fact.get("role", ""))
        duties = _quotes(evidence, fact.get("duties", []), preserve_qualifiers=True)
        results = [
            value
            for value in _quotes(evidence, fact.get("results", []), preserve_qualifiers=True)
            if not _FUTURE_RESULT.search(value)
        ]
        if kind == "project" and not duties or kind == "work" and not (role or duties):
            continue
        timing, recency = _time_label(
            _quotes(evidence, fact.get("dates", [])), fact.get("date_conflict", False)
        )
        category = fact.get("category")
        if not isinstance(category, str):
            category = ""
        # 同类优先有交付、有清楚职责，质量接近时优先较新。
        rank = (bool(results), min(len(duties), 2), recency)
        prefix = " ".join(part for part in (timing, organization, role) if part)
        parts = list(dict.fromkeys(x for x in [prefix, *duties[:2], *results[:1]] if x))
        sentence = "，".join(parts)
        if kind == "project":
            sentence = "项目实践：" + sentence
        key = (kind, _normalized(category).casefold()[:48] or role or (duties or [""])[0])
        if key not in choices or rank > choices[key][0]:
            choices[key] = (rank, sentence)
    # 先保证保留互补项目，避免同类工作和项目分别占用两个位置。
    work = sorted((v for k, v in choices.items() if k[0] == "work"), reverse=True)
    project = sorted(
        (v for k, v in choices.items() if k[0] == "project" and ("work", k[1]) not in choices),
        reverse=True,
    )
    selected = [*work[: 2 if project else 3], *project[: 1 if work else 3]]
    sentences = list(dict.fromkeys(sentence for _, sentence in selected))
    return "。".join(sentences) + "。" if sentences else None
