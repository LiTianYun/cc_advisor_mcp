---
description: 交付前请顾问验收
---
交付说明:{{$ARGUMENTS}}。先 advisor_list_tasks 找到对应任务;没有则 advisor_create_task 新建,
再 advisor_consult(mode="review") 验收, PASS 才算完成, FAIL 按最少修复路径返工。
