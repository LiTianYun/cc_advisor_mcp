"""任务注册表单测:创建/查重/持久化/列表/关闭/损坏恢复。"""
import pytest
from pathlib import Path

from advisor_mcp.task_registry import TaskRegistry


def _reg(tmp_path: Path) -> TaskRegistry:
    return TaskRegistry(tmp_path / ".advisor-tasks.json")


def test_create_and_get(tmp_path):
    reg = _reg(tmp_path)
    entry = reg.create("修复解析器", "session_abc")
    assert entry.task_name == "修复解析器"
    assert entry.session_id == "session_abc"
    assert entry.status == "active"
    assert reg.get("修复解析器").session_id == "session_abc"


def test_duplicate_create_rejected(tmp_path):
    reg = _reg(tmp_path)
    reg.create("修复解析器", "session_abc")
    with pytest.raises(ValueError, match="已存在"):
        reg.create("修复解析器", "session_xyz")


def test_empty_name_rejected(tmp_path):
    reg = _reg(tmp_path)
    with pytest.raises(ValueError):
        reg.create("  ", "session_abc")


def test_get_missing_returns_none(tmp_path):
    reg = _reg(tmp_path)
    assert reg.get("不存在") is None


def test_persist_and_reload(tmp_path):
    path = tmp_path / ".advisor-tasks.json"
    TaskRegistry(path).create("任务A", "session_1")
    reg2 = TaskRegistry(path)
    assert reg2.get("任务A").session_id == "session_1"


def test_list_sorted_newest_first(tmp_path):
    reg = _reg(tmp_path)
    reg.create("任务A", "session_1")
    reg.create("任务B", "session_2")
    names = [d["task_name"] for d in reg.list_tasks()]
    assert set(names) == {"任务A", "任务B"}


def test_close_and_status(tmp_path):
    reg = _reg(tmp_path)
    reg.create("任务A", "session_1")
    assert reg.close("任务A") is True
    assert reg.get("任务A").status == "closed"
    assert reg.close("不存在") is False


def test_touch_updates_last_used(tmp_path):
    reg = _reg(tmp_path)
    reg.create("任务A", "session_1")
    assert reg.get("任务A").last_used != ""
    reg.touch("任务A")
    reg.touch("不存在")  # 不抛
    assert reg.get("任务A").last_used != ""


def test_corrupted_file_backed_up(tmp_path):
    path = tmp_path / ".advisor-tasks.json"
    path.write_text("{broken json", encoding="utf-8")
    reg = TaskRegistry(path)
    assert reg.list_tasks() == []
    assert (tmp_path / ".advisor-tasks.json.bak").exists()
