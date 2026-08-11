"""把顾问人格 system.md 安装到 kimi 用户级 agent 目录(不碰 default agent)。"""
import shutil
from pathlib import Path


def install(home: Path | None = None) -> tuple[Path, str]:
    """复制 kimi_agent/system.md 到 ~/.kimi-code/agents/advisor-mcp/,返回 (目标路径, 状态文案)。

    目标文件已与源一致时不重复覆盖,返回"已是最新"。
    """
    home = Path(home) if home else Path.home()
    dst_dir = home / ".kimi-code" / "agents" / "advisor-mcp"
    src = Path(__file__).resolve().parent.parent / "kimi_agent" / "system.md"
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / "system.md"
    if dst.exists() and dst.read_bytes() == src.read_bytes():
        return dst, "已是最新,无需更新"
    shutil.copy2(src, dst)
    return dst, "已安装(覆盖更新)"


if __name__ == "__main__":
    dst, msg = install()
    print(f"{msg}: {dst}")
