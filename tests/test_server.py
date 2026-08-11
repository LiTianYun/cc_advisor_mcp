"""server 核心函数单测:注入假 kimi client + 独立绑定表 + 假当前会话文件,不真调 kimi。"""
import json
from unittest import mock

import pytest

from advisor_mcp.server import (
    _close_impl,
    _consult_impl,
    _create_task_impl,
    _current_cc_session,
    _list_impl,
    _resolve_entry,
    _session_file_for,
)


@pytest.fixture
def ctx(tmp_path):
    """注入假 kimi client + 独立绑定表 + 当前会话文件的上下文。"""
    fake = mock.Mock()
    fake.start_session.return_value = "session_fake"
    fake.consult.return_value = {"text": "方案文本", "actions": [{"name": "Glob", "ok": True, "result": "x"}]}
    from advisor_mcp.task_registry import TaskRegistry
    cur = tmp_path / "current.json"
    cur.write_text(json.dumps({"session_id": "cc_dialog_1", "cwd": str(tmp_path)}, ensure_ascii=False),
                   encoding="utf-8")
    return {
        "kimi": fake,
        "registry": TaskRegistry(tmp_path / ".advisor-tasks.json"),
        "cwd": tmp_path,
        "current_session_file": cur,
    }


def test_current_session_reads_injected_file(ctx):
    assert _current_cc_session(ctx) == "cc_dialog_1"


def test_current_session_missing_file(ctx):
    ctx["current_session_file"] = ctx["current_session_file"].with_suffix(".nope")
    assert _current_cc_session(ctx) is None


def test_session_file_isolated_by_cwd(monkeypatch):
    """不同工作目录定位不同会话文件(hook 与 server 算法一致,多窗口不互覆)。"""
    monkeypatch.setattr("pathlib.Path.home", staticmethod(lambda: __import__("pathlib").Path("C:/fakehome")))
    f1 = _session_file_for(__import__("pathlib").Path("C:/WorkSpace/AI_TOOL/daemonkey-agent"))
    f2 = _session_file_for(__import__("pathlib").Path("C:/A_KGDZ_SVN/APP/BMUTesterProject"))
    assert f1 != f2
    # 同一 cwd(含大小写/尾分隔符差异)定位同一文件
    f3 = _session_file_for(__import__("pathlib").Path("c:/workspace/ai_tool/daemonkey-agent/"))
    assert f1 == f3


def test_create_task_starts_kimi_and_binds(ctx):
    out = _create_task_impl(ctx, "修复解析器", "让解析器不卡死")
    assert "修复解析器" in out
    assert "顾问" in out
    ctx["kimi"].start_session.assert_called_once()
    assert ctx["registry"].get("cc_dialog_1").session_id == "session_fake"


def test_create_task_passes_goal_to_session(ctx):
    _create_task_impl(ctx, "任务A", "目标内容", context="背景内容")
    args, kwargs = ctx["kimi"].start_session.call_args
    assert kwargs["agent"] == "advisor-mcp"
    assert "目标内容" in kwargs["goal"]
    assert "背景内容" in kwargs["goal"]


def test_create_task_reuses_same_dialog(ctx):
    """对话级复用:同对话二次 create 不新建 kimi 会话,只改名。"""
    _create_task_impl(ctx, "任务A", "g")
    out = _create_task_impl(ctx, "任务B", "g2")
    assert "复用" in out
    assert ctx["kimi"].start_session.call_count == 1  # 只建过一次
    assert ctx["registry"].get("cc_dialog_1").task_name == "任务B"


def test_create_task_force_new_starts_second_session(ctx):
    _create_task_impl(ctx, "任务A", "g")
    _create_task_impl(ctx, "任务B", "g2", force_new=True)
    assert ctx["kimi"].start_session.call_count == 2


def test_create_task_without_current_session_rejected(ctx):
    ctx["current_session_file"] = ctx["current_session_file"].with_suffix(".nope")
    with pytest.raises(ValueError, match="对话标识"):
        _create_task_impl(ctx, "任务A", "g")


def test_consult_defaults_to_current_dialog(ctx):
    _create_task_impl(ctx, "任务A", "g")
    ctx["kimi"].consult.reset_mock()
    ctx["kimi"].consult.return_value = {"text": "破局方案", "actions": []}
    out = _consult_impl(ctx, "卡住了", mode="unstick")
    assert "破局方案" in out
    assert ctx["kimi"].consult.call_args.args[0] == "session_fake"
    assert "根因" in ctx["kimi"].consult.call_args.args[1]  # unstick 前缀已注入


def test_consult_with_explicit_task_id(ctx):
    """显式 task_id 走 find_by_name,可咨询其他对话的会话。"""
    _create_task_impl(ctx, "任务A", "g")
    # 第二个对话(不同 session)绑定同名会话
    from advisor_mcp.task_registry import TaskRegistry
    other = ctx["registry"]
    other.create("cc_dialog_2", "其他会话", kimi_session_id="session_other")
    ctx["kimi"].consult.return_value = {"text": "他山方案", "actions": []}
    out = _consult_impl(ctx, "x", task_id="其他会话")
    assert "他山方案" in out
    assert ctx["kimi"].consult.call_args.args[0] == "session_other"


def test_consult_no_binding_rejected(ctx):
    with pytest.raises(ValueError, match="没有可用顾问绑定"):
        _consult_impl(ctx, "x")


def test_consult_closed_rejected(ctx):
    _create_task_impl(ctx, "任务A", "g")
    _close_impl(ctx)
    with pytest.raises(ValueError, match="没有可用顾问绑定"):
        _consult_impl(ctx, "x")


def test_consult_invalid_mode(ctx):
    _create_task_impl(ctx, "任务A", "g")
    with pytest.raises(ValueError, match="mode 非法"):
        _consult_impl(ctx, "x", mode="chat")


def test_list_shows_binding(ctx):
    _create_task_impl(ctx, "任务A", "g")
    out = _list_impl(ctx)
    assert "任务A" in out
    assert "active" in out


def test_list_empty(ctx):
    assert "(还没有绑定" in _list_impl(ctx)


def test_close_defaults_to_current_dialog(ctx):
    _create_task_impl(ctx, "任务A", "g")
    assert "已关闭" in _close_impl(ctx)
    assert ctx["registry"].get("cc_dialog_1").status == "closed"


def test_close_explicit_task_id(ctx):
    _create_task_impl(ctx, "任务A", "g")
    out = _close_impl(ctx, task_id="任务A")
    assert "任务A" in out
    assert ctx["registry"].get("cc_dialog_1").status == "closed"


def test_close_without_binding_rejected(ctx):
    with pytest.raises(ValueError, match="没有可关闭的绑定"):
        _close_impl(ctx)
