---
description: 开工前请顾问出施工单
---
任务目标:{{$ARGUMENTS}}。先 advisor_create_task 登记(已有绑定会自动复用,不会重复开
kimi 会话),再 advisor_consult(mode="blueprint") 发起咨询,随后 advisor_poll 取回
结构化施工单,照着施工单执行。
