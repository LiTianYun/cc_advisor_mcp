"""纪律资产单测:CLAUDE.md / slash commands / settings.json 内容断言。"""
import json
from pathlib import Path

_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


def _read(rel: str) -> str:
    return (_TEMPLATES / rel).read_text(encoding="utf-8")


def test_claude_md_three_wakeup_points():
    md = _read("CLAUDE.md")
    assert "blueprint" in md and "unstick" in md and "review" in md
    assert "复用" in md  # 同任务复用纪律


def test_claude_md_cost_discipline():
    md = _read("CLAUDE.md")
    assert "顾问" in md and "别" in md


def test_commands_all_present():
    for name in ("advisor", "blueprint", "review"):
        md = _read(f"commands/{name}.md")
        assert "advisor" in md  # 命令体引导调用 advisor 工具


def test_settings_permissions():
    data = json.loads(_read("settings.json"))
    perms = data["permissions"]
    assert "mcp__advisor-mcp__advisor_list_tasks" in perms["allow"]
    for tool in ("advisor_create_task", "advisor_consult", "advisor_close_task"):
        assert f"mcp__advisor-mcp__{tool}" in perms["ask"]
