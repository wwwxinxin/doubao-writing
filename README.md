# 豆包写作

AI Agent 长篇小说写作应用的本地桌面版原型。

当前版本已完成 M0 工程底座、M1 大纲规划、单章蓝图、流式正文、审稿修复、事实账本、实体状态归约和伏笔提醒：

- FastAPI 本地后端；
- SQLite 数据库与自动建表；
- 项目、大纲、章节、章节版本、异步任务、模型 Trace 数据模型；
- 模型连通性测试接口；
- L1 总纲 AI 生成、版本列表、编辑保存、批准锁定；
- L2 卷纲生成与批准，且强制依赖已批准 L1；
- 章节规划生成、批准，并安全同步到章节列表；
- 已有正文的章节不会被重新规划覆盖；
- 最小后台任务系统：任务创建、执行状态、进度、错误信息、任务查询、失败重试和排队取消；
- 单章施工蓝图 AI 生成、JSON 编辑保存、蓝图版本和批准锁定；
- 蓝图批准后章节进入待生成正文状态；
- 基于已批准蓝图进行 SSE 流式 AI 正文生成；
- AI 正文完成后自动保存为独立章节版本并更新字数和章节状态；
- 对最新正文进行结构化 AI 审稿，输出评分、问题等级、依据和修改建议；
- 基于审稿意见流式生成修复稿，并保存为 `ai_fixed` 版本；
- 支持“审稿 → 流式修复 → 复审”自动闭环，可配置最大修复轮数，并选择仅阻断、阻断+重要或全部问题的修复范围；
- 支持项目级审稿偏好：优先维度、忽略维度和额外审稿/修复要求；忽略维度会在 Prompt 和结构化结果过滤中同时生效；
- 审稿记录与修复版本关联，支持多轮审稿追溯；
- 支持从正文抽取事实、状态变化和伏笔事件，人工确认后进入事实账本；
- 支持人工新增、编辑和删除事实；人工新增内容直接确认并进入连续性上下文；
- 将已确认事件归约为实体当前状态卡，并按稳定伏笔键跟踪埋设、推进、回收和长期未推进提醒；
- 正文生成、审稿和修复会自动注入上一章结尾、实体状态卡和未回收伏笔；
- 上下文按当前章节蓝图/摘要做轻量相关性排序，可召回较早章节的相关正文片段，并提供字符预算、条目裁剪和注入统计；
- 提供章节连续性上下文与项目级连续性总览接口；
- 支持按章节/项目查询后台任务历史，并在任务面板中重试失败任务或取消排队任务；
- 支持导出完整 JSON 备份（大纲、章节、版本、审稿、事实、任务和模型 Trace）以及 Markdown 正文合集；
- 支持将 JSON 备份导入为新的项目副本，自动重映射章节、版本、审稿、事实和任务关联，不覆盖现有项目；
- 项目创建、章节创建和正文手动保存；
- 无需 Node 构建的本地网页界面；
- 一键启动并自动打开浏览器。

当前取消仅针对尚未开始的排队任务；运行中的模型请求不强制杀死，避免中断后留下半写入版本。下一步按 `docs/小说生成内核_优化落地版_v2.md` 实现更强的全文/向量检索、更细的审稿策略与规则模板、SSE 生成任务恢复/取消和真实模型联调。

## 快速开始

需要 Python 3.12。项目已安装 [uv](https://docs.astral.sh/uv/) 时，在项目目录执行：

```powershell
uv sync
uv run python run_desktop.py
```

启动后会自动打开：

```text
http://127.0.0.1:8765
```

也可以手动创建虚拟环境：

```powershell
py -V:Astral/CPython3.12.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run_desktop.py
```

## 模型配置

复制环境变量模板：

```powershell
Copy-Item .env.example .env
```

然后在 `.env` 中填写：

```text
OPENAI_API_KEY=你的密钥
OPENAI_BASE_URL=兼容接口地址
DEFAULT_MODEL=模型名称
```

未配置模型时，项目管理和章节编辑功能仍可使用，AI 生成接口会返回“模型未配置”。

## 目录结构

```text
app/
  main.py              # FastAPI 入口
  config.py            # 本地配置
  database.py          # SQLite 引擎和会话
  models.py            # 数据库模型
  schemas.py           # API 数据结构
  routers/             # API 路由
  agents/              # 大纲、规划和蓝图 Agent
  services/            # 任务、蓝图和 Trace 服务
  llm/                 # 模型网关
frontend/              # 本地前端页面
data/                  # SQLite 数据库和导出文件
docs/                  # 架构方案文档
```

## 常用命令

```powershell
# 初始化数据库
uv run python scripts/init_db.py

# 启动服务
uv run python run_desktop.py

# 运行蓝图、正文、审稿修复自动循环、事实抽取、状态归约和伏笔总览测试
uv run python scripts/test_blueprint_flow.py

# 查看数据库文件
# data/doubao_writing.db
```

## Git 与 GitHub

本仓库默认使用 `main` 分支。远程仓库：

```text
https://github.com/wwwxinxin/doubao-writing
```
