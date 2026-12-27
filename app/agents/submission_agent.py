from __future__ import annotations

import re

from app.models import Project
from app.services.prompt_registry_service import get_prompt

SUBMISSION_PROMPT_VERSION = "submission_outline_v1"
SUBMISSION_AGENT_NAME = "submission_agent"

DEFAULT_SYSTEM_PROMPT = """你是资深长篇小说编辑与投稿顾问，负责把作品资料整理成一份可以直接发给编辑或平台的作品介绍与投稿大纲。
只输出 Markdown 格式的投稿大纲，不要输出解释、寒暄、审稿报告或代码块。
必须严格依据作者提供的资料，不得编造资料中没有的人名、事件、数值或设定；资料缺失处写“（待作者补充）”。
如果资料之间有冲突，以已批准大纲和正文为准，并在最后的“作者核对提示”中列出需要核对的地方（最多 5 条）。
语言要像可以投稿的作品介绍：先抓人，再讲清世界、人物、主线与分卷看点，避免空泛形容词堆砌。"""


def clean_markdown_output(content: str) -> str:
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", text)
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3].rstrip()
    return text.strip()


class SubmissionAgent:
    name = SUBMISSION_AGENT_NAME
    prompt_version = SUBMISSION_PROMPT_VERSION

    @staticmethod
    def build_outline_messages(
        project: Project,
        source_context: str,
        instruction: str | None = None,
    ) -> list[dict[str, str]]:
        system = get_prompt("submission_outline_system", DEFAULT_SYSTEM_PROMPT)

        user = f"""请为下面的小说生成一份完整、可直接用于投稿的 Markdown 投稿大纲。

作品名：《{project.title}》
题材：{project.genre or '未指定'} / {project.sub_genre or '未指定'}
目标字数：{project.target_words or '未定'}
一句话简介：{project.logline or '未填写'}
风格指南：{project.style_guide or '未填写'}

作者补充要求（可为空）：
{(instruction or '').strip() or '无'}

作品资料：
{source_context}

请按以下结构输出（一级标题必须是一级标题 Markdown；每节内容具体、可核对）：
# 《{project.title}》投稿大纲
## 一、作品名片
用简短列表写清：书名、题材标签、篇幅/状态、目标读者或平台（资料未提供则写待补充）、一句话简介。
## 二、作品简介
200-350 字，像真实投稿简介一样有钩子、有主角、有核心冲突和悬念。
## 三、核心卖点
3-5 条，每条一句话，说清差异化和读者为什么想看。
## 四、世界观设定
### 世界背景
### 金手指 / 核心设定
### 背景事件
## 五、主角档案
写清姓名、身份、性格、目标、缺陷/限制、成长弧光；资料不足处标“（待作者补充）”。
## 六、主要人物与关系
列出重要配角、反派或势力，说明与主角的关系及故事作用。
## 七、分卷剧情大纲
按已确认卷目标或分卷写；每卷包含主要剧情、推进和卷末钩子。没有分卷资料时写“（待作者补充）”，不要凭空编卷。
## 八、开篇钩子与节奏规划
说明开篇前 3 章怎么抓人、爽点/情绪点如何递进，尽量引用已写正文或章节规划。
## 九、后续走向与结局方向
只写资料中有依据的方向；未确定则写可拓展方向和待确认点。
## 十、作者核对提示
列出资料缺失、冲突或投稿前必须核对的事项（最多 5 条）。"""

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]