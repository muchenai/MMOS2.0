import pytest

from modules.hr.use_cases.work_experience_rules import summarize


@pytest.fixture
def chapter_nine():
    a = dict(
        category="内容审核",
        kind="work",
        organization="A 公司",
        role="实习",
        dates=["2024.03–2024.08"],
        duties=["审核短视频字幕", "复核争议样本"],
        results=["整理并交付两版审核指引"],
    )
    b = dict(
        category="内容审核",
        kind="work",
        organization="B 公司",
        role="内容审核实习",
        dates=["2025 年暑期"],
        duties=["协助处理日常审核工作"],
        results=[],
    )
    project = dict(
        category="语音转写",
        kind="project",
        organization="课程项目",
        role="",
        dates=["2023 年"],
        duties=["本人负责中文语音转写", "逐条标记方言误识别片段"],
        results=[],
    )
    sections = [
        "A 公司：2024.03–2024.08 实习，审核短视频字幕、复核争议样本，整理并交付两版审核指引。",
        "B 公司：2025 年暑期做内容审核实习，协助处理日常审核工作。",
        "课程项目：2023 年本人负责中文语音转写，逐条标记方言误识别片段。",
    ]
    for fact, section in zip((a, b, project), sections, strict=True):
        fact["evidence"] = [section]
    return "\n".join(sections), [a, b, a, project]


def test_chapter_nine_selects_complementary_grounded_experiences(chapter_nine):
    text, facts = chapter_nine
    summary = summarize(text, facts)
    assert summary.count("。") == 2
    assert "2024.03–2024.08（约 6 个月）" in summary
    assert "A 公司" in summary and "B 公司" not in summary
    assert "字幕" in summary and "两版审核指引" in summary
    assert "项目实践：2023 年" in summary and "语音转写" in summary


@pytest.mark.parametrize("raw", ["2023年", "8 个月", "2023年初至今"])
def test_preserves_original_imprecise_dates(raw):
    text = f"{raw} 任招聘专员"
    assert raw in summarize(
        text, [dict(kind="work", role="招聘专员", dates=[raw], evidence=[text])]
    )


def test_conflicting_periods_and_unsupported_fields_are_not_written():
    text = "B 公司实习：2024.3–2024.8，也记为2024.3–2024.9。参与复核，团队交付两版。"
    summary = summarize(
        text,
        [
            dict(
                kind="work",
                organization="B 公司",
                role="实习",
                dates=["2024.3–2024.8", "2024.3–2024.9"],
                evidence=[text],
                duties=["参与复核", "主导复核"],
                results=["团队交付两版", "个人交付三版"],
            )
        ],
    )
    assert summary == "B 公司 实习，参与复核，团队交付两版。"


def test_cutting_evidence_short_cannot_remove_qualifiers_or_change_ownership():
    text = "任审核实习生。参与复核争议样本，团队交付两版。朋友负责配音录制。"
    facts = [
        dict(
            kind="work",
            role="审核实习生",
            evidence=["任审核实习生", "复核争议样本", "交付两版"],
            duties=["复核争议样本"],
            results=["交付两版"],
        ),
        dict(kind="project", evidence=["配音录制"], duties=["配音录制"]),
    ]
    assert summarize(text, facts) == "审核实习生。"


def test_skill_project_title_and_uncertain_ownership_do_not_become_an_experience():
    text = "课程项目：语音标注。熟悉剪辑。朋友负责字幕审核。"
    assert (
        summarize(
            text,
            [
                dict(kind="project", organization="课程项目", evidence=["课程项目：语音标注"]),
                dict(kind="uncertain", duties=["朋友负责字幕审核"]),
            ],
        )
        is None
    )
