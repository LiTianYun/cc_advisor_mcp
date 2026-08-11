"""提示词资产单测:mode 前缀映射 + 顾问人格 system.md 内容。"""
import pytest

from advisor_mcp.prompts import MODE_PREFIX, build_consult_message

_KIMI_AGENT_MD = None


def _agent_md() -> str:
    global _KIMI_AGENT_MD
    if _KIMI_AGENT_MD is None:
        from pathlib import Path
        _KIMI_AGENT_MD = (Path(__file__).resolve().parent.parent
                          / "kimi_agent" / "system.md").read_text(encoding="utf-8")
    return _KIMI_AGENT_MD


def test_mode_prefixes_all_present():
    assert {"blueprint", "unstick", "review"} <= set(MODE_PREFIX)


def test_blueprint_prefix_mentions_construction_order():
    assert "施工单" in MODE_PREFIX["blueprint"]


def test_unstick_prefix_mentions_root_cause():
    assert "根因" in MODE_PREFIX["unstick"]


def test_review_prefix_mentions_pass_fail():
    assert "PASS/FAIL" in MODE_PREFIX["review"]


def test_plain_message_no_prefix():
    assert build_consult_message("帮我看看这个") == "帮我看看这个"


def test_message_with_mode_gets_prefix():
    msg = build_consult_message("帮我看看这个", mode="blueprint")
    assert msg.startswith(MODE_PREFIX["blueprint"])
    assert "帮我看看这个" in msg


def test_unknown_mode_raises():
    with pytest.raises(ValueError, match="mode 非法"):
        build_consult_message("x", mode="chat")


def test_agent_md_identity():
    md = _agent_md()
    assert "顾问" in md
    assert "别寒暄" in md
    assert "advisor-mcp" in md


def test_agent_md_discipline():
    md = _agent_md()
    assert "只被召唤时进场" in md
    assert "证据说话" in md
