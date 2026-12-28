from __future__ import annotations

from app.models import Chapter
from app.services.prompt_registry_service import get_prompt

FACT_EXTRACT_PROMPT_VERSION = "fact_extract_v2"

DEFAULT_SYSTEM_PROMPT = """你是小说连续性事实抽取器。
只从当前章节正文中抽取已经明确发生、后续需要保持一致的事实、状态变化、伏笔操作和角色认知边界。
不要推测未写明的动机、未来剧情或作者意图。只输出 JSON，不要输出 Markdown 代码块。"""


class FactAgent:
    name = "fact_agent"
    prompt_version = FACT_EXTRACT_PROMPT_VERSION

    @staticmethod
    def build_extract_messages(chapter: Chapter, content: str) -> list[dict[str, str]]:
        system = get_prompt("fact_extract_system", DEFAULT_SYSTEM_PROMPT)

        user = f"""当前章节：第 {chapter.chapter_no} 章《{chapter.title or '未命名'}》

正文：
{content}

输出 JSON 结构：
{{
  "events": [
    {{
      "event_type": "fact/state_change/foreshadow/knowledge",
      "operation": "plant/advance/recover",
      "entity_type": "character/location/item/relationship/goal/power/world/threat/other",
      "entity_name": "相关实体名称；knowledge 时填写“谁知道”的角色名",
      "foreshadow_key": "同一伏笔跨章节复用的稳定英文/拼音标识，例如 missing_sister_phone；非伏笔可留空",
      "foreshadow_title": "伏笔短标题；非伏笔可留空",
      "knowledge_key": "同一认知对象跨章节复用的稳定标识，例如 sister_in_name_list；非 knowledge 可留空",
      "knowledge_title": "被认知的信息短句，例如“阿荞的姐姐阿莘在失踪名单上”；非 knowledge 可留空",
      "knowledge_state": "knows/does_not_know/suspects/mistaken；仅 knowledge 填写",
      "content": "一句话描述可复用的连续性事实",
      "confidence": 0.0
    }}
  ]
}}

规则：
- event_type=fact：人物身份、关系、物品归属、地点规则、已确认信息等静态事实；
- event_type=state_change：位置、伤势、情绪、目标、关系、持有物、能力等发生变化；
- event_type=foreshadow：伏笔的埋设、推进或回收，operation 必填；同一伏笔在后续章节必须复用相同 foreshadow_key；
- event_type=knowledge：只记录对后续剧情重要的角色认知边界（秘密、身份、线索、危险、关系真相），entity_name 必须是知道/不知道/怀疑的角色名；只有正文明确写出该角色知道、不知道、怀疑或误以为时才记录，不要从“没提到”推测“不知道”；knowledge_state 只能是 knows（明确知道）、does_not_know（明确不知道/被隐瞒）、suspects（明确怀疑但未证实）、mistaken（明确误以为）；
- knowledge 的 content 写成“角色名+认知状态+信息”，例如“沈砚不知道阿荞的姐姐阿莘在失踪名单上”；同一信息在后续章节状态变化时复用相同 knowledge_key；
- foreshadow_title 只用于伏笔卡片展示，例如“妹妹的异常短信”；
- 每条 content 应能脱离上下文理解，但不要摘抄过长段落；
- 没有可靠事实时返回空数组。"""

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
