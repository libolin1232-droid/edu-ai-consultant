# 新对话续接提示词

如果以后重新开一个 Codex 对话，可以把下面这段直接发给新对话：

```text
请先阅读 D:\教培ai项目\context-pack 里的文件，再阅读 D:\教培ai项目\AGENTS.md。

这是一个 K12 教培咨询师 AI 转化助手项目，用户不是程序员，需要你用通俗中文解释，优先直接推进开发。

当前目标是继续完善产品 MVP：咨询师工作台、客户池、独立跟进页、跟进日历、AI 攻单建议、学科知识语料库、流失复盘。

请先确认当前 Git 状态和最近提交，再根据 context-pack/03_next_plan.md 继续推进。不要破坏已有功能，开发后更新 dev-logs，并提交 Git。
```

## 新对话建议先执行的检查

```powershell
cd D:\教培ai项目
git status --short
git log --oneline -5
.\.venv\Scripts\python.exe -m compileall app
```

## 启动服务

```powershell
.\start_dev.ps1
```

如果 8000 端口被占用，可以换端口或先停止占用进程。

## 演示入口

```text
http://127.0.0.1:8000/demo
```
