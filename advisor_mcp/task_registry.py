"""对话注册表:CC 对话 session_id → kimi 会话 的绑定,JSON 落盘持久化。

对话级绑定:一个 CC 对话(由 UserPromptSubmit hook 写入的 session_id 标识)
对应一个 kimi 顾问会话;同一对话内多次 create 复用同一 kimi 会话
(上下文延续省 token),显式 force_new 才新开。
"""
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class TaskEntry:
    """一条绑定记录:CC 对话 id ↔ kimi 会话 id + 会话名(展示用)。"""
    cc_session_id: str
    task_name: str
    session_id: str        # kimi 会话 id
    created_at: str
    status: str = "active"   # active | closed
    last_used: str = ""


class TaskRegistry:
    """绑定表:以 cc_session_id 为键,落盘 JSON,server 重启可恢复。"""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._tasks: dict[str, TaskEntry] = {}
        self._load()

    def _load(self) -> None:
        """读取绑定表;文件损坏时备份原文件后从空表开始。"""
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            try:
                self._path.rename(self._path.with_suffix(".json.bak"))
            except Exception:
                pass
            return
        for cc_sid, d in raw.items():
            self._tasks[cc_sid] = TaskEntry(**d)

    def _save(self) -> None:
        """把绑定表原子写回磁盘(先写临时文件再替换)。"""
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({k: asdict(v) for k, v in self._tasks.items()},
                       ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        tmp.replace(self._path)

    def create(self, cc_session_id: str, task_name: str,
               kimi_session_id: str | None = None) -> TaskEntry:
        """登记绑定或对话内复用。

        - 该 CC 对话已有 active 绑定 → 复用:仅改名,不换 kimi 会话
          (kimi_session_id 传不传都一样,省一次 start_session)
        - 无绑定或已关闭 → 新建记录(需 kimi_session_id);旧 closed 记录被覆盖
        """
        cc_sid = cc_session_id.strip()
        name = task_name.strip()
        if not cc_sid:
            raise ValueError("cc_session_id 不能为空")
        if not name:
            raise ValueError("task_name 不能为空")
        existing = self._tasks.get(cc_sid)
        if existing is not None and existing.status == "active":
            # 对话级复用:同一对话内改名,不换 kimi 会话(上下文延续)
            existing.task_name = name
            self.touch(cc_sid)
            return existing
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        entry = TaskEntry(cc_session_id=cc_sid, task_name=name,
                          session_id=kimi_session_id or "", created_at=now, last_used=now)
        self._tasks[cc_sid] = entry
        self._save()
        return entry

    def get(self, cc_session_id: str) -> TaskEntry | None:
        """按 CC 对话 id 查绑定;不存在返回 None。"""
        return self._tasks.get(cc_session_id.strip())

    def find_by_name(self, task_name: str) -> TaskEntry | None:
        """按会话名查绑定(显式 task_id 场景);同名多条时优先 active。"""
        name = task_name.strip()
        best: TaskEntry | None = None
        for e in self._tasks.values():
            if e.task_name == name:
                if e.status == "active":
                    return e
                best = best or e
        return best

    def touch(self, cc_session_id: str) -> None:
        """更新最后使用时间(consult 后调用);记录不存在时静默跳过。"""
        entry = self._tasks.get(cc_session_id.strip())
        if entry:
            entry.last_used = time.strftime("%Y-%m-%dT%H:%M:%S")
            self._save()

    def list_tasks(self) -> list[dict]:
        """全部绑定(按创建时间倒序),dict 供 JSON 序列化。"""
        items = [asdict(e) for e in self._tasks.values()]
        items.sort(key=lambda d: d["created_at"], reverse=True)
        return items

    def close(self, cc_session_id: str) -> bool:
        """标记该对话绑定完成;不存在返回 False。"""
        entry = self._tasks.get(cc_session_id.strip())
        if not entry:
            return False
        entry.status = "closed"
        self._save()
        return True
