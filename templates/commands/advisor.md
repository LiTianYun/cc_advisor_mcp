---
description: 请顾问(kimi 贵模型)介入当前任务
---
用户需要顾问介入:{{$ARGUMENTS}}。先 advisor_list_tasks 看是否已有对应任务:
- 有 → advisor_consult 带原 task_id 复用(顾问记得上下文)
- 没有 → advisor_create_task 建新任务,再 advisor_consult
