---
description: 交付前请顾问验收
---
交付说明:{{$ARGUMENTS}}。先 advisor_list_tasks 确认本对话已有绑定;没有则
advisor_create_task 登记(自动复用),再 advisor_consult(mode="review") 发起验收,
随后 advisor_poll 取回结论:PASS 才算完成, FAIL 按最少修复路径返工。
