"""advisor-mcp 的 UserPromptSubmit hook:把当前 CC 对话标识落盘,供 MCP server 做对话级绑定。

按工作目录 hash 分文件写(~/.claude/advisor-current-session-<hash>.json),
多窗口互不覆盖;server 端按自己 cwd 算同样的 hash 读对应文件。

部署到 ~/.claude/advisor-hook.py,并在用户级 settings.json 的 UserPromptSubmit
hooks 数组里追加一条:
    {"type": "command", "command": "python 'C:/Users/L/.claude/advisor-hook.py'", "timeout": 10}
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path


def session_file_for(cwd: str) -> Path:
    """按规范化 cwd 的 hash 定位本窗口的会话标识文件(与 server 端算法一致)。"""
    key = hashlib.sha256(os.path.normcase(str(Path(cwd).resolve())).encode("utf-8")).hexdigest()[:8]
    return Path.home().joinpath(".claude", f"advisor-current-session-{key}.json")


def main() -> None:
    """读 hook 事件 JSON(session_id/cwd),按 cwd 分文件写入摘要。

    MCP server 读同算法文件做对话级绑定;解析或写盘失败不影响主流程。
    """
    try:
        d = json.load(sys.stdin)
    except Exception:
        return
    out = {"session_id": d.get("session_id") or "", "cwd": d.get("cwd") or "", "ts": time.time()}
    try:
        target = session_file_for(d.get("cwd") or "")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


if __name__ == "__main__":
    main()
