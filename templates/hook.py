"""advisor-mcp 的 UserPromptSubmit hook:把当前 CC 对话标识落盘,供 MCP server 做对话级绑定。

按「事件 cwd hash + 会话前 8 位」分文件写(~/.claude/advisor-current-session-<hash>-<sid8>.json),
每个 CC 窗口写各自文件,同工程双窗口互不覆盖;server 端 glob 全部候选文件,
按文件内容里的 cwd 与 server 是否同工程(祖先/后代)过滤,取最新作为当前对话标识(无超时机制,崩溃残留靠 mtime 排序兜底)。

部署到 ~/.claude/advisor-hook.py,并在用户级 settings.json 的 UserPromptSubmit
hooks 数组里追加一条(<home> 换成家目录绝对路径,JSON 里 ~ 不展开):
    {"type": "command", "command": "python '<home>/.claude/advisor-hook.py'", "timeout": 10}
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path


def session_file_for(cwd: str, session_id: str = "") -> Path:
    """按规范化 cwd 的 hash + 会话前缀定位本窗口的会话标识文件(与 server 端算法一致)。"""
    key = hashlib.sha256(os.path.normcase(str(Path(cwd).resolve())).encode("utf-8")).hexdigest()[:8]
    name = f"advisor-current-session-{key}"
    if session_id:
        name += f"-{session_id[:8]}"
    return Path.home().joinpath(".claude", f"{name}.json")


def main() -> None:
    """读 hook 事件 JSON(session_id/cwd),按 cwd hash + 会话分文件写入摘要。

    同时删除同 cwd 的 legacy 单文件(旧版命名),避免它凭借旧 mtime 抢占新文件;
    解析或写盘失败不影响主流程。
    """
    try:
        d = json.load(sys.stdin)
    except Exception:
        return
    out = {"session_id": d.get("session_id") or "", "cwd": d.get("cwd") or "", "ts": time.time()}
    try:
        target = session_file_for(d.get("cwd") or "", d.get("session_id") or "")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        # legacy 单文件只可能来自旧版 hook,删掉避免旧 mtime 干扰新 glob 取最新
        legacy = session_file_for(d.get("cwd") or "")
        if legacy != target:
            legacy.unlink(missing_ok=True)
    except Exception:
        pass


if __name__ == "__main__":
    main()
