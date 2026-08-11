"""install_agent 单测:复制 system.md 到 kimi 用户级 agent 目录(monkeypatch HOME)。"""
from pathlib import Path

from advisor_mcp.install_agent import install


def test_install_copies_system_md(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    dst = install()
    assert dst.exists()
    text = dst.read_text(encoding="utf-8")
    assert "顾问" in text and "别寒暄" in text


def test_installed_md_has_frontmatter(tmp_path, monkeypatch):
    """kimi 0.34 要求 agent 文件带 YAML frontmatter,否则跳过发现(回归测试)。"""
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    dst = install()
    text = dst.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "name: advisor-mcp" in text and "description:" in text


def test_install_creates_agent_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    install()
    assert (tmp_path / ".kimi-code" / "agents" / "advisor-mcp" / "system.md").exists()
