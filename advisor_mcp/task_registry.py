"""任务注册表:task_name → kimi session_id 的绑定,JSON 落盘持久化。"""
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class TaskEntry:
    """一个任务的绑定记录:中文任务名 ↔ kimi 会话 id。"""
    task_name: str
    session_id: str
    created_at: str
    status: str = "active"   # active | closed
    last_used: str = ""


class TaskRegistry:
    """绑定表:以 task_name 为键,落盘 JSON,server 重启可恢复。"""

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
        for name, d in raw.items():
            self._tasks[name] = TaskEntry(**d)

    def _save(self) -> None:
        """把绑定表原子写回磁盘(先写临时文件再替换)。"""
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({k: asdict(v) for k, v in self._tasks.items()},
                       ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        tmp.replace(self._path)

    def create(self, task_name: str, session_id: str) -> TaskEntry:
        """登记新任务;同名已存在抛 ValueError(提示复用)。"""
        name = task_name.strip()
        if not name:
            raise ValueError("task_name 不能为空")
        if name in self._tasks:
            raise ValueError(f"任务已存在: {name} · 请复用(consult 带同一 task_id)")
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        entry = TaskEntry(task_name=name, session_id=session_id, created_at=now, last_used=now)
        self._tasks[name] = entry
        self._save()
        return entry

    def get(self, task_name: str) -> TaskEntry | None:
        """按名字查绑定;不存在返回 None。"""
        return self._tasks.get(task_name.strip())

    def touch(self, task_name: str) -> None:
        """更新最后使用时间(consult 后调用);任务不存在时静默跳过。"""
        entry = self._tasks.get(task_name.strip())
        if entry:
            entry.last_used = time.strftime("%Y-%m-%dT%H:%M:%S")
            self._save()

    def list_tasks(self) -> list[dict]:
        """全部任务(按创建时间倒序),dict 供 JSON 序列化。"""
        items = [asdict(e) for e in self._tasks.values()]
        items.sort(key=lambda d: d["created_at"], reverse=True)
        return items

    def close(self, task_name: str) -> bool:
        """标记任务完成;不存在返回 False。"""
        entry = self._tasks.get(task_name.strip())
        if not entry:
            return False
        entry.status = "closed"
        self._save()
        return True
