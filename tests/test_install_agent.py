"""install_agent 单测:复制 system.md 到 kimi 用户级 agent 目录(monkeypatch HOME)。"""
from pathlib import Path

from advisor_mcp.install_agent import install


def test_install_copies_system_md(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    dst, msg = install()
    assert dst.exists()
    assert msg == "已安装(覆盖更新)"
    text = dst.read_text(encoding="utf-8")
    assert "顾问" in text and "别寒暄" in text


def test_install_reports_up_to_date(tmp_path, monkeypatch):
    """二次安装:内容一致时不再覆盖,提示已是最新。"""
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    dst1, _ = install()
    dst2, msg = install()
    assert dst1 == dst2
    assert msg == "已是最新,无需更新"


def test_installed_md_has_frontmatter(tmp_path, monkeypatch):
    """kimi 0.34 要求 agent 文件带 YAML frontmatter,否则跳过发现(回归测试)。"""
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    dst, _ = install()
    text = dst.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "name: advisor-mcp" in text and "description:" in text


def test_install_creates_agent_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    install()
    assert (tmp_path / ".kimi-code" / "agents" / "advisor-mcp" / "system.md").exists()
