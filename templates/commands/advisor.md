---
description: 请顾问(kimi 贵模型)介入当前任务
---
用户需要顾问介入:{{$ARGUMENTS}}。本对话的顾问会话绑定由 advisor_create_task 管理
(默认复用当前会话,上下文延续)。直接 advisor_consult 发消息即可;若想指定其他会话,
先 advisor_list_tasks 查会话名再传 task_id。
