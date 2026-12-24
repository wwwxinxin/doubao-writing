# 豆包写作

AI Agent 长篇小说写作应用的本地桌面版原型。

当前版本是 M0/M1 起步骨架，已包含：

- FastAPI 本地后端；
- SQLite 数据库与自动建表；
- 项目、章节、章节版本、异步任务、模型 Trace 基础模型；
- 项目创建和章节内容保存接口；
- 无需 Node 构建的本地网页界面；
- 一键启动并自动打开浏览器。

后续按 `docs/小说生成内核_优化落地版_v2.md` 逐步实现大纲、蓝图、正文生成、连续性检查和版本回滚。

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
  agents/              # 小说 Agent（后续实现）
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

# 查看数据库文件
# data/doubao_writing.db
```

## Git 与 GitHub

本仓库默认使用 `main` 分支。远程仓库：

```text
https://github.com/wwwxinxin/doubao-writing
```
