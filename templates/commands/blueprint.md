---
description: 开工前请顾问出施工单
---
任务目标:{{$ARGUMENTS}}。先 advisor_list_tasks 查是否已有对应任务;没有则 advisor_create_task,
再 advisor_consult(mode="blueprint") 出结构化施工单,照着施工单执行。
