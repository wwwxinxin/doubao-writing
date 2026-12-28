from __future__ import annotations

import json
from typing import Any

from app.agents.base import (
    build_date_anchor_guard,
    count_text_words,
    render_compress_length_constraint,
    render_fix_length_constraint,
    resolve_word_bounds,
)
from app.models import Chapter, Project
from app.services.prompt_registry_service import get_prompt
from app.services.review_config_service import (
    get_review_config,
    render_fix_instructions,
    render_review_instructions,
)

REVIEW_PROMPT_VERSION = "review_v6"
FIX_PROMPT_VERSION = "fix_v7"
TARGETED_FIX_PROMPT_VERSION = "fix_targeted_v3"
COMPRESS_PROMPT_VERSION = "length_compress_v1"

DEFAULT_REVIEW_SYSTEM_PROMPT = """你是严格的长篇小说章节审稿编辑，负责检查正文是否执行了施工蓝图，并识别连续性、人物、节奏、伏笔和文风问题。
只输出 JSON，不要输出 Markdown 代码块或正文改写。
评分标准：90 分以上可直接进入下一环节；75-89 分建议修复；低于 75 分需要修复。
只有不存在 blocker/major 问题且总分不低于 80 时，passed 才能为 true。
如果作者明确要求忽略某个维度，不得输出该维度的问题。
时间线与数字核对要求：连续性上下文中的【时间线与数字锚点】是硬参考；正文出现日期、年份、年龄、失踪/相识年数、潮汐时刻与锚点冲突，或同一章内前后数字自相矛盾、章首重复上一章结尾时，应判为 major 并指出原文证据。锚点没有给出的农历/公历/星期换算不要自行臆测为矛盾，但明确自相矛盾的换算仍要指出。若用户消息包含【日期锚点约束（最高优先级）】，则蓝图虽提到日期/星期但蓝图与连续性上下文都没有可核对的“月-日”或完整日期锚点：正文使用“明天/次日”等相对时间即视为合理，不得仅因未换算成具体日历日期或星期就判 blocker/major，最多记为 minor 并建议作者补充日期锚点。
角色认知边界要求：连续性上下文中的【角色认知边界】是硬约束；正文若让角色提前知道其“不知道”的秘密、把“怀疑”写成已证实事实、或把“误以为”当作客观真相，应判为 major 并引用原文证据。
修复复核要求：如果用户消息列出“上一轮待复核问题”，必须在 previous_issue_checks 中逐项复核并给出 resolved / persists / uncertain 及正文依据，不得遗漏；只有当前正文确实已经不存在该问题时才标 resolved。"""

DEFAULT_FIX_SYSTEM_PROMPT = """你是小说正文修复引擎。请根据审稿意见和施工蓝图修改当前章节，输出完整修订后的正文。
不要解释修改点，不要输出审稿报告、标题或 Markdown 代码块。
保留原文中有效的情节、对话和文风，只针对问题做必要修改；不得改变章节核心事件顺序和章末钩子，除非审稿意见明确要求且蓝图允许。
修复必须逐项处理审稿报告里的 blocker/major 问题；日期、年份、年龄、失踪/相识年数、潮汐时刻必须与连续性上下文中的【时间线与数字锚点】一致，不得自行换算农历/公历/星期，锚点未给出换算时用模糊表述；若用户消息包含【日期锚点约束（最高优先级）】，不得凭空补造具体日期或星期，审稿意见要求补日期时改为保留“明天/次日”等相对时间并修复其他问题；不得重写上一章已经发生的事件或在章首重复上一章结尾；严格遵守【角色认知边界】，不得让角色提前知道其不知道的信息，若剧情需要获知必须补写可信来源。
必须遵守用户消息给出的【篇幅硬约束】和蓝图目标字数区间：修复后不得超出上限，超长时优先压缩重复描写、次要动作与解释性句子，但保留必写事件、关键线索和章末钩子。"""

DEFAULT_TARGETED_FIX_SYSTEM_PROMPT = """你是小说正文局部定向修复引擎。只输出 JSON，不要输出 Markdown 代码块、解释或完整正文。
任务：根据审查报告，对当前章节做最小必要修改，只替换有问题的片段，其余原文必须逐字保留。
输出 JSON：{"patches":[{"issue":"对应问题编号或简述","find":"原文中一段精确、连续、唯一的待替换文字","replace":"替换后的文字"}]}
必须遵守：
1. find 必须从“待修复正文”中逐字复制连续片段（通常 1-3 句、40-300 字），在原文中只能出现一次；不得使用省略号、改写或概括原文。
2. replace 只包含同一位置的修改后文字；不要新增与问题无关的情节，不要改变段落顺序，不要输出全文。
3. 优先逐项处理审查报告中的 blocker/major 问题；日期、年份、年龄、失踪/相识年数、潮汐时刻必须与连续性上下文中的【时间线与数字锚点】一致，不得自行换算农历/公历/星期，锚点未给出换算时用模糊表述；若用户消息包含【日期锚点约束（最高优先级）】，不得凭空补造具体日期或星期，审查意见要求补日期时改为保留相对时间并修复其他问题；不得在章首重复上一章结尾；严格遵守【角色认知边界】，不得让角色提前知道其“不知道”的信息，若剧情需要获知必须补写可信来源。
4. 若某个问题需要重写大量段落或调整结构，不要强行拆补丁；只返回能够安全局部修复的补丁，其余问题交给下一轮复审。
5. 若没有可安全应用的补丁，返回 {"patches": []}。"""



DEFAULT_COMPRESS_SYSTEM_PROMPT = """你是小说正文篇幅压缩编辑。你的唯一任务是积极压缩字数，把正文压到目标上限以下（通常还要比硬上限再低 3%–5%，为硬上限留出余量），不处理审稿意见。
在保持原意、事件顺序和关键信息不变的前提下：删除重复的环境描写、次要动作、解释性句子、同义反复与可删减的次要细节；合并可合并的段落；把啰嗦句子改写得紧凑。可以改写句子，但不得新增蓝图之外的情节、设定、人物、对话或心理描写。
必须保留全部必写事件、关键证据、人物动机变化和章末钩子。
只输出完整修订版正文，不要解释、标题、Markdown 代码块或压缩说明。"""


class ReviewAgent:
    name = "review_agent"
    prompt_version = REVIEW_PROMPT_VERSION

    @staticmethod
    def build_review_messages(
        project: Project,
        chapter: Chapter,
        draft: str,
        blueprint: dict[str, Any],
        l1_markdown: str,
        l2_markdown: str,
        continuity_context: str = "暂无已确认的跨章事实。",
        previous_issues: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, str]]:
        review_config = get_review_config(project)
        review_instructions = render_review_instructions(review_config)
        system = get_prompt("review_system", DEFAULT_REVIEW_SYSTEM_PROMPT)

        actual_words = count_text_words(draft)
        bounds = resolve_word_bounds(blueprint, chapter, project)
        date_guard = build_date_anchor_guard(blueprint, continuity_context)
        if bounds:
            word_low, word_high = bounds
            length_note = (
                f"正文实测字数：{actual_words} 字（程序按汉字/中文标点/英文数字词统计；蓝图目标区间 {word_low}–{word_high} 字）。"
                "字数是否超限必须以该实测值为准，不要凭阅读感觉估计字数；"
                "不超过硬上限的正文不应判为篇幅超限，超出硬上限但未超过 10% 属轻微问题，不要仅因字数判 major。"
            )
        else:
            length_note = f"正文实测字数：{actual_words} 字（程序统计）。"

        previous_note = ""
        if previous_issues:
            compact_previous = [
                {
                    "fingerprint": str(issue.get("fingerprint") or ""),
                    "severity": str(issue.get("severity") or ""),
                    "category": str(issue.get("category") or ""),
                    "description": str(issue.get("description") or ""),
                    "evidence": str(issue.get("evidence") or "")[:160],
                }
                for issue in previous_issues
                if isinstance(issue, dict)
            ]
            previous_note = (
                "\n上一轮待复核问题（修复后必须逐项复核）：\n"
                + json.dumps(compact_previous, ensure_ascii=False, indent=2)
                + "\n"
            )

        user = f"""作品：{project.title}
题材：{project.genre or '未指定'}
风格：{project.style_guide or '未指定'}

{review_instructions or '无额外审稿偏好。'}

L1 总纲：
{l1_markdown}

L2 卷纲：
{l2_markdown}

连续性上下文：
{continuity_context}{date_guard}

当前章节：第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》
{length_note}
章节规划：
{chapter.summary or '无'}

已批准蓝图：
{json.dumps(blueprint, ensure_ascii=False, indent=2)}

待审正文：
{draft}
{previous_note}
输出 JSON 结构：
{{
  "score": 0,
  "passed": false,
  "summary": "总体评价",
  "issues": [
    {{
      "severity": "blocker/major/minor",
      "category": "blueprint/continuity/character/pacing/foreshadow/dialogue/prose/other",
      "description": "问题描述",
      "evidence": "正文中的依据或相关片段",
      "suggestion": "可执行的修改建议"
    }}
  ],
  "previous_issue_checks": [
    {{
      "fingerprint": "上一轮问题的 fingerprint；没有上一轮问题时返回 []",
      "status": "resolved/persists/uncertain",
      "note": "当前正文中的复核依据"
    }}
  ]
}}
如果没有问题，issues 返回空数组；如果用户消息没有提供上一轮问题，previous_issue_checks 返回空数组。"""

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def build_fix_messages(
        project: Project,
        chapter: Chapter,
        draft: str,
        blueprint: dict[str, Any],
        review: dict[str, Any],
        continuity_context: str = "暂无已确认的跨章事实。",
    ) -> list[dict[str, str]]:
        review_config = get_review_config(project)
        fix_instructions = render_fix_instructions(review_config)
        system = get_prompt("fix_system", DEFAULT_FIX_SYSTEM_PROMPT)
        bounds = resolve_word_bounds(blueprint, chapter, project)
        length_constraint = render_fix_length_constraint(bounds, count_text_words(draft))
        date_guard = build_date_anchor_guard(blueprint, continuity_context)

        user = f"""作品：{project.title}
章节：第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》

连续性上下文：
{continuity_context}{date_guard}

{fix_instructions}

施工蓝图：
{json.dumps(blueprint, ensure_ascii=False, indent=2)}

审稿报告：
{json.dumps(review, ensure_ascii=False, indent=2, default=str)}

待修复正文：
{draft}
{length_constraint}

请输出完整修订版正文。"""

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def build_targeted_fix_messages(
        project: Project,
        chapter: Chapter,
        draft: str,
        blueprint: dict[str, Any],
        review: dict[str, Any],
        continuity_context: str = "暂无已确认的跨章事实。",
    ) -> list[dict[str, str]]:
        review_config = get_review_config(project)
        fix_instructions = render_fix_instructions(review_config)
        system = get_prompt("fix_targeted_system", DEFAULT_TARGETED_FIX_SYSTEM_PROMPT)
        actual_words = count_text_words(draft)
        bounds = resolve_word_bounds(blueprint, chapter, project)
        date_guard = build_date_anchor_guard(blueprint, continuity_context)
        if bounds:
            word_low, word_high = bounds
            length_note = (
                f"当前正文实测 {actual_words} 字，蓝图目标区间 {word_low}–{word_high} 字；"
                "局部补丁不得让篇幅明显超出上限。"
            )
        else:
            length_note = f"当前正文实测 {actual_words} 字。"

        user = f"""作品：{project.title}
章节：第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》

连续性上下文：
{continuity_context}{date_guard}

{fix_instructions}

施工蓝图：
{json.dumps(blueprint, ensure_ascii=False, indent=2)}

审稿报告：
{json.dumps(review, ensure_ascii=False, indent=2, default=str)}

{length_note}

待修复正文：
{draft}

请只输出 JSON 补丁：{{"patches":[{{"issue":"...","find":"...","replace":"..."}}]}}"""
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def build_compress_messages(
        project: Project,
        chapter: Chapter,
        draft: str,
        blueprint: dict[str, Any],
        retry_hint: str | None = None,
    ) -> list[dict[str, str]]:
        system = get_prompt("length_compress_system", DEFAULT_COMPRESS_SYSTEM_PROMPT)
        bounds = resolve_word_bounds(blueprint, chapter, project)
        current_words = count_text_words(draft)
        length_constraint = render_compress_length_constraint(bounds, current_words)
        scenes = blueprint.get("scenes") if isinstance(blueprint.get("scenes"), list) else []
        must_happen = blueprint.get("must_happen")
        if not must_happen and scenes:
            must_happen = [
                str(scene.get("goal")).strip()
                for scene in scenes
                if isinstance(scene, dict) and str(scene.get("goal") or "").strip()
            ]
        compact_blueprint = {
            "summary": blueprint.get("summary") or "",
            "must_happen": must_happen or [],
            "character_decisions": [
                {
                    "name": arc.get("name"),
                    "decision": arc.get("decision"),
                }
                for arc in (blueprint.get("character_arcs") or [])
                if isinstance(arc, dict) and arc.get("decision")
            ],
            "foreshadow_ops": blueprint.get("foreshadow_ops") or [],
            "chapter_end_hook": blueprint.get("chapter_end_hook") or "",
        }
        user = f"""任务：积极压缩下面正文的篇幅，在保留情节和关键信息的前提下改写啰嗦句子、合并段落并删减次要内容；不新增任何情节，不处理审稿意见。
作品：{project.title}
章节：第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》

必须保留的关键信息（仅用于核对，不需要把每条要点展开成完整场景或解释）：
{json.dumps(compact_blueprint, ensure_ascii=False)}

待压缩正文（当前约 {current_words} 字）：
{draft}
{length_constraint}

请输出压缩后的完整正文，篇幅必须达到本次压缩目标；不要输出标题、解释或压缩说明。"""
        if retry_hint:
            user += f"\n\n{retry_hint}"
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def build_chunk_compress_messages(
        project: Project,
        chapter: Chapter,
        chunk_text: str,
        budget_words: int,
        chunk_index: int,
        total_chunks: int,
    ) -> list[dict[str, str]]:
        system = get_prompt("length_compress_system", DEFAULT_COMPRESS_SYSTEM_PROMPT)
        chunk_words = count_text_words(chunk_text)
        user = f"""任务：压缩下面小说正文片段，把这一段的篇幅压到不超过 {budget_words} 字（当前约 {chunk_words} 字）。只改写本片段，不新增情节，不处理审稿意见。
作品：{project.title}
章节：第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》

要求：合并重复动作与解释，压缩环境、心理和过渡描写，保留关键动作、对白、证据线索和原有事件顺序；不要输出标题、解释或压缩说明。
只压缩下面正文片段（第 {chunk_index}/{total_chunks} 段）：
{chunk_text}"""
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def build_fix_continue_messages(
        project: Project,
        chapter: Chapter,
        draft: str,
        blueprint: dict[str, Any],
        review: dict[str, Any],
        existing_content: str,
        continuity_context: str = "暂无已确认的跨章事实。",
    ) -> list[dict[str, str]]:
        messages = ReviewAgent.build_fix_messages(
            project=project,
            chapter=chapter,
            draft=draft,
            blueprint=blueprint,
            review=review,
            continuity_context=continuity_context,
        )
        prefix = (existing_content or "").strip()
        messages[-1]["content"] += f"""

上一次修复生成在输出过程中中断，已经产生的修复稿片段如下：
{prefix}

请从该片段末尾继续输出剩余修订正文。不要重复、解释或概括已有片段，不要输出标题或代码块；最终仍需保证情节、人物、审稿修复点和章末钩子完整。"""
        return messages

    @staticmethod
    def render_markdown(data: dict[str, Any]) -> str:
        issues = data.get("issues") if isinstance(data.get("issues"), list) else []
        lines = [
            f"# 审稿报告：{data.get('score', '?')} 分",
            "",
            f"结论：{'通过' if data.get('passed') else '需要修复'}",
            "",
            "## 总评",
            str(data.get("summary") or "无"),
            "",
            "## 问题清单",
        ]

        if not issues:
            lines.append("- 未发现需要修复的问题。")
        else:
            for index, issue in enumerate(issues, start=1):
                if not isinstance(issue, dict):
                    continue
                lines.extend(
                    [
                        f"### {index}. [{issue.get('severity', 'minor')}] {issue.get('category', 'other')}",
                        f"- 问题：{issue.get('description', '')}",
                        f"- 依据：{issue.get('evidence', '')}",
                        f"- 建议：{issue.get('suggestion', '')}",
                        "",
                    ]
                )

        return "\n".join(lines)
