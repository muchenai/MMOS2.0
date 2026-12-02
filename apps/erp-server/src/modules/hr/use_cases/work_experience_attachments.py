"""Multi-attachment deduplication, role classification, page merge, and identity guard."""

import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePath

from django.views.decorators.debug import sensitive_variables

from modules.integration import services as integration

_MAX_MERGED_TEXT = 60_000
_CJK_GAP = re.compile(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])")
_DECLARED_NAME = re.compile(r"姓\s*名\s*[：:]\s*([\u4e00-\u9fff]{2,4})")
_FILENAME_BOSS_NAME = re.compile(r"】\s*([\u4e00-\u9fff]{2,4})(?:\s+\d|\s*作品|\s*\(|\.|$)")
_SCHOOL = re.compile(
    r"([\u4e00-\u9fff]{2,14}(?:大学|高等专科学校|职业技术学校|职业学院|音乐学院|"
    r"美术学院|经贸学院|工程学院|科技学院|传媒学院|师范学院|翻译学院|外事学院|"
    r"工商学院|艺术学院|电影学院|戏剧学院|财经学院|医学院|体育学院))"
)
_NAME_STOPWORDS = {
    "性别",
    "年龄",
    "出生",
    "手机",
    "电话",
    "邮箱",
    "民族",
    "籍贯",
    "学历",
    "个人",
    "简历",
    "求职",
    "联系",
    "基本信息",
    "先生",
    "女士",
    "小姐",
    "同学",
}
_SCHOOL_STOPWORDS = {
    "人工智能学院",
    "信息技术学院",
    "计算机学院",
    "软件学院",
    "继续教育学院",
    "建筑与艺术学院",
    "毕业院校",
    "就读院校",
    "重点大学",
    "双一流大学",
    "普通大学",
    "本科大学",
}
_RESUME_EXPERIENCE_CUES = (
    "工作经历",
    "实习经历",
    "工作经验",
    "实践经历",
    "项目经历",
    "项目经验",
    "任职经历",
)
_RESUME_HEADER_CUES = (
    *_RESUME_EXPERIENCE_CUES,
    "教育背景",
    "教育经历",
    "求职意向",
    "个人简历",
    "基本信息",
    "personal resume",
    "resume",
)
_CERTIFICATE_CUES = (
    "japanese-language proficiency",
    "日本語能力",
    "tem8",
    "tem-8",
    "certified translator",
    "翻译专业资格",
    "成绩合格",
    "特此证明",
    "特发成绩证明",
    "证书编号",
    "雅思成绩",
    "ielts",
    "大学英语六级",
    "大学英语四级",
)
_CERTIFICATE_NAME_CUES = ("专八", "雅思", "ielts", "jlpt", "证书", "成绩单")
_PORTFOLIO_NAME_CUES = (
    "作品集",
    "portfolio",
    "portofolio",
    "剧本",
    "拆片",
    "效果图",
    "概设",
    "翻译成果",
    "美学解读",
)
_PORTFOLIO_HEAD_CUES = (
    "作品集",
    "portfolio",
    "portofolio",
    "故事梗概",
    "期末作业",
    "微电影剧本",
    "拉片样本",
    "镜号时长",
)


@dataclass(frozen=True)
class _ParsedAttachment:
    index: int
    name: str
    text: str
    is_image: bool
    pages: int | None
    doc_date: str


def _normalize_cjk(text):
    return _CJK_GAP.sub("", text or "")


def _clean_owner_name(name):
    cleaned = _normalize_cjk((name or "").strip())
    if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", cleaned) and cleaned not in _NAME_STOPWORDS:
        return cleaned
    return ""


def _declared_name(name, text):
    norm_text = _normalize_cjk(text)
    match = _DECLARED_NAME.search(norm_text)
    if match:
        candidate = match.group(1)
        if candidate not in _NAME_STOPWORDS and not candidate.endswith(("先生", "女士", "小姐")):
            return candidate
    boss = _FILENAME_BOSS_NAME.search(name or "")
    if boss:
        candidate = boss.group(1)
        if candidate not in _NAME_STOPWORDS and not candidate.endswith(("先生", "女士", "小姐")):
            return candidate
    return ""


def _extract_schools(text):
    norm = _normalize_cjk(text)
    schools = set()
    for match in _SCHOOL.finditer(norm):
        school = match.group(1)
        # Strip common leading punctuation/label prefixes glued to school names.
        for prefix in ("毕业院校", "就读院校", "毕业于", "学校", "院校", "本科", "硕士", "专科"):
            if school.startswith(prefix) and len(school) - len(prefix) >= 4:
                school = school[len(prefix) :]
        if school and school not in _SCHOOL_STOPWORDS and school[0] not in "本该某贵我在的":
            schools.add(school)
    return schools


def _schools_overlap(first, second):
    return any(a == b or a in b or b in a for a in first for b in second)


def _has_any(text, cues):
    lower = text.lower()
    norm = _normalize_cjk(text)
    return any(cue in norm or cue in lower for cue in cues)


def _classify(item: _ParsedAttachment):
    name_lower = item.name.lower()
    norm_text = _normalize_cjk(item.text)
    head = norm_text[:200].lower()
    has_experience = _has_any(item.text, _RESUME_EXPERIENCE_CUES)
    has_header = _has_any(item.text, _RESUME_HEADER_CUES)

    if not has_experience:
        if any(cue in name_lower for cue in _CERTIFICATE_NAME_CUES) or _has_any(
            item.text, _CERTIFICATE_CUES
        ):
            return "certificate"
        non_space = re.sub(r"\s+", "", item.text)
        if (
            item.is_image
            and not has_header
            and len(non_space) >= 100
            and sum(ch.isdigit() for ch in non_space) / len(non_space) >= 0.55
        ):
            return "certificate"

    has_resume_in_name = "简历" in name_lower or "resume" in name_lower
    if any(cue in name_lower for cue in _PORTFOLIO_NAME_CUES) and not has_resume_in_name:
        return "portfolio"
    if not has_experience and any(cue in head for cue in _PORTFOLIO_HEAD_CUES):
        return "portfolio"
    if (
        item.pages is not None
        and item.pages >= 6
        and not has_experience
        and "求职意向" not in norm_text
    ):
        return "portfolio"
    return "resume"


def _verify_single_identity(item: _ParsedAttachment, owner):
    if not owner:
        return
    norm_text = _normalize_cjk(item.text)
    if owner in norm_text:
        return
    declared = _declared_name(item.name, item.text)
    if declared and declared != owner:
        raise integration.ResumeError("resume_identity_mismatch")


def _verify_group_identity(items: list[_ParsedAttachment], owner):
    # 1. Explicit different person names across attachments or against owner.
    declared_names = set()
    owner_matched = False
    for item in items:
        norm_text = _normalize_cjk(item.text)
        if owner and owner in norm_text:
            owner_matched = True
        declared = _declared_name(item.name, item.text)
        if declared:
            declared_names.add(declared)
            if owner and declared != owner and owner not in norm_text:
                raise integration.ResumeError("resume_identity_mismatch")
    if len(declared_names) > 1:
        raise integration.ResumeError("resume_identity_mismatch")
    if owner and declared_names and not owner_matched and owner not in declared_names:
        raise integration.ResumeError("resume_identity_mismatch")

    # 2. Same-name different-person guard via disjoint university sets.
    school_sets = [schools for item in items if (schools := _extract_schools(item.text))]
    for idx, first in enumerate(school_sets):
        for second in school_sets[idx + 1 :]:
            if not _schools_overlap(first, second):
                raise integration.ResumeError("resume_identity_conflict")


def _image_sort_key(item: _ParsedAttachment):
    stem = PurePath(item.name).stem.lower()
    generic = stem in {"image", "resume", "attachment", "img", "photo"} or bool(
        re.fullmatch(r"[0-9a-f{}-]{16,}", stem)
    )
    has_personal_header = int(
        _has_any(
            item.text,
            ("基本信息", "个人简历", "教育背景", "教育经历", "求职意向", "personal resume"),
        )
    )
    if generic:
        return (0, -has_personal_header, item.index)
    return (1, stem, item.index)


@sensitive_variables()
def resolve_resume_text(provider, attachments, *, expected_name=""):
    """Deduplicate, classify, verify identity, and return unified resume text."""
    raw_items = [attachments] if isinstance(attachments, dict) else list(attachments or [])
    if not raw_items:
        raise integration.ResumeError("resume_text_unavailable")

    unique = []
    seen_hashes = set()
    for item in raw_items:
        content = item.get("content") or b""
        digest = sha256(content).hexdigest()
        if digest in seen_hashes:
            continue
        seen_hashes.add(digest)
        unique.append(item)

    parsed: list[_ParsedAttachment] = []
    last_error = None
    for idx, item in enumerate(unique):
        name = item.get("name") or "resume"
        content = item.get("content") or b""
        try:
            text = provider.read_text(name, content)
        except integration.ResumeError as exc:
            if exc.retryable or len(unique) == 1:
                raise
            last_error = exc
            continue
        meta = integration.inspect_resume_metadata(name, content)
        parsed.append(
            _ParsedAttachment(
                index=idx,
                name=name,
                text=text,
                is_image=bool(meta["is_image"]),
                pages=meta["pages"],
                doc_date=meta["doc_date"],
            )
        )

    if not parsed:
        raise last_error or integration.ResumeError("resume_text_unavailable")

    owner = _clean_owner_name(expected_name)
    if len(parsed) == 1:
        _verify_single_identity(parsed[0], owner)
        return parsed[0].text

    resumes = [item for item in parsed if _classify(item) == "resume"]
    if not resumes:
        resumes = parsed

    if len(resumes) == 1:
        _verify_single_identity(resumes[0], owner)
        return resumes[0].text

    _verify_group_identity(resumes, owner)

    if all(item.is_image for item in resumes):
        ordered = sorted(resumes, key=_image_sort_key)
        merged = "\n\n".join(item.text for item in ordered).strip()
        if len(merged) > _MAX_MERGED_TEXT:
            merged = merged[:_MAX_MERGED_TEXT]
        return merged

    docs = [item for item in resumes if not item.is_image]
    candidates = docs or resumes
    if len(candidates) == 1:
        return candidates[0].text

    with_experience = [item for item in candidates if _has_any(item.text, _RESUME_EXPERIENCE_CUES)]
    if with_experience:
        candidates = with_experience
    if len(candidates) == 1:
        return candidates[0].text

    if all(item.doc_date for item in candidates):
        newest_date = max(item.doc_date for item in candidates)
        newest = [item for item in candidates if item.doc_date == newest_date]
        if len(newest) == 1:
            return newest[0].text

    chosen = max(candidates, key=lambda item: (item.doc_date, len(item.text), -item.index))
    return chosen.text
