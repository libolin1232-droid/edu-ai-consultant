# 新对话续接提示词

如果以后重新开一个 Codex 对话，可以把下面这段直接发给新对话：

```text
请先阅读项目根目录的 AGENTS.md 和 context-pack/07_remote_handoff_2026-07-23.md，再按 context-pack/README.md 的顺序阅读其余续接资料。

这是一个 K12 教培咨询师 AI 转化助手项目，用户不是程序员，需要你用通俗中文解释，优先直接推进开发。

当前目标是继续完善产品 MVP：咨询师工作台、客户池、独立跟进页、跟进日历、AI 攻单建议、学科知识语料库、流失复盘。

请先确认当前 Git 状态和最近提交，再根据 context-pack/03_next_plan.md 继续推进。不要破坏已有功能，开发后更新 dev-logs，并提交 Git。

代码唯一来源是 https://github.com/libolin1232-droid/edu-ai-consultant.git 的 main 分支。本地 local.db、.env 和 .venv 不在 GitHub 中；不要把数据库、真实客户数据或密钥提交到远端。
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

如果网页打不开，先按 `docs/本地开发服务启动与故障处理_v1.md` 排查：确认 8000 是否监听、`/demo` 是否返回、端口是否被旧进程占用，再启动 `.\start_dev.ps1`。不要反复刷新浏览器或直接猜业务代码问题。

## 演示入口

```text
http://127.0.0.1:8000/demo
```
