"""server 核心函数单测:注入假 kimi client + 独立绑定表,不真调 kimi。"""
from unittest import mock

import pytest

from advisor_mcp.server import (
    _close_impl,
    _consult_impl,
    _create_task_impl,
    _list_impl,
)


@pytest.fixture
def ctx(tmp_path):
    """注入假 kimi client + 独立绑定表文件的上下文。"""
    fake = mock.Mock()
    fake.start_session.return_value = "session_fake"
    fake.consult.return_value = {"text": "方案文本", "actions": [{"name": "Glob", "ok": True, "result": "x"}]}
    from advisor_mcp.task_registry import TaskRegistry
    return {"kimi": fake, "registry": TaskRegistry(tmp_path / ".advisor-tasks.json")}


def test_create_task_returns_id_and_discipline(ctx):
    out = _create_task_impl(ctx, "修复解析器", "让解析器不卡死")
    assert "修复解析器" in out
    assert "顾问" in out
    ctx["kimi"].start_session.assert_called_once()


def test_create_task_passes_goal_to_session(ctx):
    _create_task_impl(ctx, "任务A", "目标内容", context="背景内容")
    args, kwargs = ctx["kimi"].start_session.call_args
    assert kwargs["agent"] == "advisor-mcp"
    assert "目标内容" in kwargs["goal"]
    assert "背景内容" in kwargs["goal"]


def test_create_task_duplicate_rejected(ctx):
    _create_task_impl(ctx, "任务A", "g")
    with pytest.raises(ValueError, match="已存在"):
        _create_task_impl(ctx, "任务A", "g")


def test_consult_uses_registered_session(ctx):
    _create_task_impl(ctx, "任务A", "g")
    ctx["kimi"].consult.reset_mock()
    ctx["kimi"].consult.return_value = {"text": "破局方案", "actions": []}
    out = _consult_impl(ctx, "任务A", "卡住了", mode="unstick")
    assert "破局方案" in out
    assert ctx["kimi"].consult.call_args.args[0] == "session_fake"
    assert "根因" in ctx["kimi"].consult.call_args.args[1]  # unstick 前缀已注入


def test_consult_unknown_task(ctx):
    with pytest.raises(ValueError, match="任务不存在"):
        _consult_impl(ctx, "不存在的任务", "x")


def test_consult_closed_task_rejected(ctx):
    _create_task_impl(ctx, "任务A", "g")
    _close_impl(ctx, "任务A")
    with pytest.raises(ValueError, match="任务不存在或已关闭"):
        _consult_impl(ctx, "任务A", "x")


def test_consult_invalid_mode(ctx):
    _create_task_impl(ctx, "任务A", "g")
    with pytest.raises(ValueError, match="mode 非法"):
        _consult_impl(ctx, "任务A", "x", mode="chat")


def test_list_shows_tasks(ctx):
    _create_task_impl(ctx, "任务A", "g")
    out = _list_impl(ctx)
    assert "任务A" in out
    assert "active" in out


def test_list_empty(ctx):
    assert "(还没有任务" in _list_impl(ctx)


def test_close_and_missing(ctx):
    _create_task_impl(ctx, "任务A", "g")
    assert "已关闭" in _close_impl(ctx, "任务A")
    with pytest.raises(ValueError, match="任务不存在"):
        _close_impl(ctx, "没有的")
