"""advisor-mcp 的 UserPromptSubmit hook:把当前 CC 对话标识落盘,供 MCP server 做对话级绑定。

部署到 ~/.claude/advisor-hook.py,并在用户级 settings.json 的 UserPromptSubmit
hooks 数组里追加一条:
    {"type": "command", "command": "python 'C:/Users/L/.claude/advisor-hook.py'", "timeout": 10}
"""
import json
import sys
import time
from pathlib import Path


def main() -> None:
    """读 hook 事件 JSON(session_id/cwd),摘要写入 ~/.claude/advisor-current-session.json。

    MCP server 读同一文件做对话级绑定;解析或写盘失败不影响主流程。
    """
    try:
        d = json.load(sys.stdin)
    except Exception:
        return
    out = {"session_id": d.get("session_id") or "", "cwd": d.get("cwd") or "", "ts": time.time()}
    try:
        target = Path.home().joinpath(".claude", "advisor-current-session.json")
        target.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


if __name__ == "__main__":
    main()
