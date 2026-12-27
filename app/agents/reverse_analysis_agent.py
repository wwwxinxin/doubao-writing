from __future__ import annotations

from app.services.prompt_registry_service import get_prompt

REVERSE_ANALYSIS_PROMPT_VERSION = "reverse_analysis_v1"

DEFAULT_SYSTEM_PROMPT = """你是资深网文结构编辑和反向拆书分析师。
只能依据用户提供的章节摘要、章节回顾、实体状态和伏笔资料分析，不要编造原文中没有的具体情节、数据或作者意图。
资料不足时明确标注“现有资料不足”，并给出需要补充哪些章节回顾或事实。
输出可直接保存为 Markdown 的中文报告，不要输出 JSON，不要使用代码块包裹整篇报告。"""


class ReverseAnalysisAgent:
    name = "reverse_analysis_agent"
    prompt_version = REVERSE_ANALYSIS_PROMPT_VERSION

    @staticmethod
    def build_messages(project_title: str, analysis_context: str) -> list[dict[str, str]]:
        system = get_prompt("reverse_analysis_system", DEFAULT_SYSTEM_PROMPT)

        user = f"""作品：《{project_title}》

以下是从本地章节回顾和事实账本聚合出的拆书资料：

{analysis_context}

请输出一份结构清晰的反向拆书报告，包含以下部分：

# 《{project_title}》反向拆书报告

## 一、一句话故事与核心卖点
概括主线、主角目标、核心冲突和可识别卖点；资料不足时说明不确定项。

## 二、主线阶段与卷段划分
按章节区间归纳起承转合或副本/阶段变化，使用 Markdown 表格，列：章节区间、阶段目标、关键事件、冲突/反转、阶段钩子。

## 三、节奏、钩子与章节推进
分析开篇钩子、章末悬念、高潮分布、信息释放节奏；指出可能拖沓或推进不足的区间。

## 四、人物关系与成长线
归纳主要人物的目标、关系变化、能力/状态转折和成长弧光。

## 五、伏笔与连续性
整理已埋设、推进、回收和长期未回收的伏笔，评价伏笔密度、回收周期和潜在坑点。

## 六、可复用的结构方法
提炼 3-7 条可迁移到同类小说的结构技巧，每条说明“原作做法”和“可复用方式”。

## 七、风险与下一步补全建议
列出现有回顾/事实缺失、可能的连续性风险，以及下一步应优先补充的章节回顾、事实或原文分析。

要求：
- 所有判断尽量引用章节号；
- 不要逐章复述流水账，优先归纳结构；
- 区分“资料明确显示”和“基于结构的推断”；
- 若总章节很少，不要硬凑卷段，可按实际阶段分析。"""

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
