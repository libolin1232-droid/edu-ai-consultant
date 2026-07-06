# 教培咨询师 AI 转化助手

面向 K12 教培机构咨询转化场景的 FastAPI 后端项目。

## 当前范围
- 咨询师用户与权限
- 客户档案管理
- 跟进记录管理
- AI 建议接口骨架

## 本地开发
1. 复制 `.env.example` 为 `.env`
2. 创建虚拟环境：`D:\psychopy\python.exe -m venv .venv`
3. 安装依赖：`.\.venv\Scripts\python.exe -m pip install -r requirements.txt`
4. 本地演示可先使用默认 SQLite：`.\.venv\Scripts\python.exe -m app.scripts.create_tables`
5. 创建演示用户：`.\.venv\Scripts\python.exe -m app.scripts.seed_demo_data`
6. 启动服务：`.\start_dev.ps1`
7. 打开展示页：`http://127.0.0.1:8000/demo`
8. 打开客户池：`http://127.0.0.1:8000/customer-pool`
9. 打开跟进日历：`http://127.0.0.1:8000/followup-calendar`
10. 从客户池或今日回访提示板进入独立跟进页，也可以直接访问：`http://127.0.0.1:8000/followup-workbench`

## 演示账号
- 手机号：`13800000000`
- 密码：`demo123456`

## 当前演示能力
- 咨询师工作台
- 今日重点回访提示板
- 客户建档
- 客户池概览与独立客户池页面
- 客户阶段占比图表
- 跟进日历周视图
- 邀约上门/试听时间冲突提醒
- 独立跟进工作台
- 跟进记录保存
- AI 攻单建议生成

## 多设备同步
项目已初始化 Git，建议创建 GitHub 或 Gitee 私有仓库作为远程仓库。

常用流程：
```powershell
git pull
git add .
git commit -m "更新说明"
git push
```

## 文档入口
- [AGENTS.md](D:/教培ai项目/AGENTS.md)
- [PRD](D:/教培ai项目/docs/PRD_v1_教培咨询师AI转化助手.md)
- [SOP](D:/教培ai项目/docs/SOP_v1_咨询师转化流程与跟进表单.md)
- [数据库设计](D:/教培ai项目/docs/数据库表设计_v1_教培咨询师AI转化助手.md)
- [API 设计](D:/教培ai项目/docs/API接口清单_v1_教培咨询师AI转化助手.md)
