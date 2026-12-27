from __future__ import annotations

import json
import re
from typing import Any

from app.models import Project
from app.services.prompt_registry_service import get_prompt

SEMANTIC_SEARCH_AGENT_NAME = "semantic_search_agent"
SEMANTIC_SEARCH_PROMPT_VERSION = "semantic_search_v1"
SEMANTIC_MAX_CANDIDATES = 10
SEMANTIC_MIN_RANK_SCORE = 30
SEMANTIC_MAX_KEYWORDS = 10
SEMANTIC_MAX_RANKING = 8
SEMANTIC_SNIPPET_CHARS = 280

DEFAULT_SYSTEM_PROMPT = """你是长篇小说全文检索助手。作者的搜索词可能与正文用词不同，请理解真实意图，完成三件事：
1. 生成 4-10 个适合在正文中命中的关键词：同义词、近义动作、相关物件/地点/人物称谓、因果或氛围线索；不要泛词（如“故事”“情节”“内容”“小说”“章节”），每个 2-12 个字。
2. 阅读候选片段，只保留与搜索意图真正相关的片段，按相关度从高到低排序，最多 8 条；不要因为出现相同字或同一人物就判定相关。
3. 用一句不超过 40 字的中文说明你理解作者想找什么。
如果候选片段都不相关，ranking 返回空数组，但仍要给出可用于重新检索的关键词。
只输出 JSON，不要输出 Markdown 代码块、前后解释或多余文字。

输出 JSON 结构：
{
  "interpretation": "一句话说明搜索意图",
  "keywords": ["扩展词1", "扩展词2"],
  "ranking": [
    {"id": "c1", "score": 88, "reason": "简短说明为什么相关"}
  ]
}"""


class SemanticSearchAgentError(ValueError):
    """模型返回内容无法解析为语义检索结果。"""


def _clean_text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


class SemanticSearchAgent:
    """全文检索辅助：理解查询意图、扩展关键词并重排候选片段。"""

    @staticmethod
    def build_messages(
        project: Project,
        query: str,
        candidates: list[dict[str, Any]],
        *,
        scope: str = "current",
    ) -> list[dict[str, str]]:
        system = get_prompt("semantic_search_system", DEFAULT_SYSTEM_PROMPT)

        scope_label = "全部历史版本" if scope == "versions" else "各章当前版本"
        if candidates:
            blocks = []
            for item in candidates[:SEMANTIC_MAX_CANDIDATES]:
                title = _clean_text(item.get("chapter_title"), 60) or "未命名"
                snippet = _clean_text(item.get("snippet"), SEMANTIC_SNIPPET_CHARS)
                blocks.append(
                    f"[{item['id']}] 第 {item.get('chapter_no', '?')} 章《{title}》\n{snippet}"
                )
            candidate_block = "\n\n".join(blocks)
        else:
            candidate_block = "（本地关键词检索没有召回候选片段；请给出能帮助重新检索的关键词。）"

        user = f"""作品：《{_clean_text(project.title, 80)}》
题材：{_clean_text(project.genre, 40) or '未指定'} / {_clean_text(project.sub_genre, 40) or '未指定'}
一句话故事：{_clean_text(project.logline, 160) or '未填写'}
搜索范围：{scope_label}

作者搜索词：{_clean_text(query, 200)}

候选片段：
{candidate_block}

请按 JSON 结构输出查询理解、扩展关键词和候选重排结果。"""
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def parse_json(content: str) -> dict[str, Any]:
        text = (content or "").strip()
        if not text:
            raise SemanticSearchAgentError("模型返回空内容")
        fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.DOTALL | re.IGNORECASE)
        if fenced:
            text = fenced.group(1).strip()
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            start = text.find("{")
            end = text.rfind("}")
            if start < 0 or end <= start:
                raise SemanticSearchAgentError("模型返回内容不是有效 JSON")
            try:
                data = json.loads(text[start : end + 1])
            except (TypeError, ValueError) as exc:
                raise SemanticSearchAgentError("模型返回内容不是有效 JSON") from exc
        if not isinstance(data, dict):
            raise SemanticSearchAgentError("模型返回的 JSON 不是对象")
        return data

    @staticmethod
    def normalize_result(
        data: dict[str, Any],
        candidate_ids: set[str],
    ) -> dict[str, Any]:
        interpretation = _clean_text(data.get("interpretation"), 120)

        keywords: list[str] = []
        raw_keywords = data.get("keywords")
        if isinstance(raw_keywords, str):
            raw_keywords = [raw_keywords]
        if isinstance(raw_keywords, list):
            seen_keywords: set[str] = set()
            for raw in raw_keywords:
                keyword = _clean_text(raw, 30)
                lowered = keyword.lower()
                if not keyword or lowered in seen_keywords:
                    continue
                seen_keywords.add(lowered)
                keywords.append(keyword)
                if len(keywords) >= SEMANTIC_MAX_KEYWORDS:
                    break

        ranking: list[dict[str, Any]] = []
        raw_ranking = data.get("ranking")
        if isinstance(raw_ranking, dict):
            raw_ranking = [raw_ranking]
        if isinstance(raw_ranking, list):
            seen_ids: set[str] = set()
            for raw in raw_ranking:
                if not isinstance(raw, dict):
                    continue
                candidate_id = str(raw.get("id") or "").strip()
                if candidate_id.isdigit():
                    candidate_id = f"c{candidate_id}"
                if candidate_id not in candidate_ids or candidate_id in seen_ids:
                    continue
                try:
                    score = int(round(float(raw.get("score", 0))))
                except (TypeError, ValueError):
                    score = 0
                score = max(0, min(100, score))
                if score < SEMANTIC_MIN_RANK_SCORE:
                    continue
                seen_ids.add(candidate_id)
                ranking.append(
                    {
                        "id": candidate_id,
                        "score": score,
                        "reason": _clean_text(raw.get("reason"), 100),
                    }
                )

        ranking.sort(key=lambda item: item["score"], reverse=True)
        ranking = ranking[:SEMANTIC_MAX_RANKING]

        if not interpretation and not keywords and not ranking:
            raise SemanticSearchAgentError("模型没有返回可用的查询理解、关键词或排序结果")
        return {
            "interpretation": interpretation,
            "keywords": keywords,
            "ranking": ranking,
        }