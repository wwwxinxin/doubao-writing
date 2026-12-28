"""真实模型多章写作评估试点（临时数据库，不污染正式库）。

用法：
  python scripts/live_pilot.py --limit 1 --tag smoke
  python scripts/live_pilot.py --limit 5 --tag full --baseline eval_runs/<baseline>_summary.json

输出（默认 eval_runs/ 目录）：
  live_pilot_<tag>.db / _progress.log / _summary.json / _chapters.md
摘要包含 metrics：通过率、平均修复轮数、token、耗时、回退率、预检短路次数、局部定向修复次数；
传入 --baseline 时会在 baseline_comparison 中给出各项指标相对基线的差值与改善判断。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = ROOT / "eval_runs"

parser = argparse.ArgumentParser()
parser.add_argument("--limit", type=int, default=5)
parser.add_argument("--tag", default="pilot")
parser.add_argument("--prefix", default="", help="兼容旧参数，等同于 --tag")
parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
parser.add_argument("--baseline", default="", help="基线 summary.json 路径，用于计算差值与改善判断")
parser.add_argument("--auto-fix-count", type=int, default=5)
parser.add_argument("--max-fix-rounds", type=int, default=2)
args = parser.parse_args()

PREFIX = args.tag if args.tag != "pilot" or not args.prefix else args.prefix
OUTPUT_DIR = Path(args.output_dir).resolve()
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = OUTPUT_DIR / f"live_pilot_{PREFIX}.db"
PROGRESS_LOG = OUTPUT_DIR / f"live_pilot_{PREFIX}_progress.log"
SUMMARY_PATH = OUTPUT_DIR / f"live_pilot_{PREFIX}_summary.json"
CHAPTERS_MD = OUTPUT_DIR / f"live_pilot_{PREFIX}_chapters.md"

for suffix in ("", "-wal", "-shm"):
    p = Path(str(DB_PATH) + suffix)
    if p.exists():
        p.unlink()
for extra in (PROGRESS_LOG, SUMMARY_PATH, CHAPTERS_MD):
    if extra.exists():
        extra.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH.as_posix()}"
os.environ["DOUBAO_BACKUP_KEEP"] = "3"
os.environ["PYTHONIOENCODING"] = "utf-8"

sys.path.insert(0, str(ROOT))

progress_fh = PROGRESS_LOG.open("a", encoding="utf-8")


def log(message: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {message}"
    progress_fh.write(line + "\n")
    progress_fh.flush()
    print(line, flush=True)


summary: dict = {
    "prefix": PREFIX,
    "limit": args.limit,
    "db": str(DB_PATH),
    "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    "chapters": [],
    "model_status": {},
    "totals": {},
    "errors": [],
}


def save_summary() -> None:
    SUMMARY_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:"):].strip())
        if not event_name:
            continue
        raw = "\n".join(data_lines)
        try:
            data = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            data = {"raw": raw[:300]}
        events.append((event_name, data))
    return events


def done_payload(events: list[tuple[str, dict]]) -> dict:
    done = [data for name, data in events if name == "done"]
    return done[-1] if done else {}


def word_stats(text: str) -> dict:
    chars_no_ws = len(re.sub(r"\s+", "", text or ""))
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text or ""))
    return {"chars_no_space": chars_no_ws, "cjk_chars": cjk, "total_chars": len(text or "")}


L1_MD = """# 《雾港旧钟》L1 总纲

- 题材：现代沿海小镇悬疑
- 核心悬念：雾港旧钟楼每逢大潮午夜停摆，停摆时指针会指向一名失踪者最后出现的位置；名单上的失踪者都与二十多年前一场船难有关。
- 主角：沈砚，三十岁修钟匠，祖父沈鹤年是旧钟最后一任守钟人。沈砚原本只想回港处理祖父遗物，却被卷进新一轮失踪案。
- 关键配角：阿荞，灯塔守夜人，姐姐阿莘是名单上的失踪者之一；她熟悉潮汐和港区暗道，但一直隐瞒自己的身份。
- 反派：船厂老板贺其昌，当年为掩盖走私船难真相，利用旧钟与潮汐洞制造“失踪”假象，并收买证人。
- 主题：真相像停摆的钟，需要有人重新上紧发条；但拨快时间的人也必须承担代价。
- 卷结构：全集共九章，本次试点写前五章：回港发现停摆旧钟 → 名单与守夜人 → 灯塔仓库录音 → 逆时针与潮汐洞 → 零点钟声救人与初步指认。第五章末尾留下“名单最后一页是沈砚自己的名字和明天日期”的钩子，为后四章留悬念。
- 风格：第三人称限知，克制冷静，具体动作与感官细节优先，不写全知解释，不靠堆砌形容词制造气氛，每章结尾留明确钩子。
"""

L2_MD = """# 《雾港旧钟》L2 卷纲（第一卷：停摆）

1. 第1章《停摆的旧钟》：沈砚回雾港处理祖父遗物，夜里去旧钟楼检查停摆的钟，在钟摆夹层发现一张 1998 年失踪者名单；无风夜里旧钟忽然自鸣一声。钩子：名单最下方有一行新添的字——今晚。
2. 第2章《潮汐名单》：沈砚找到祖父笔记，齿轮里藏着一张旧船票，遇到守夜人阿荞；两人核对名单，发现失踪者都出现在大潮夜。钩子：名单背面写着沈砚父亲沈泊舟的名字。
3. 第3章《灯塔下的空屋》：沈砚与阿荞进入灯塔下的旧仓库，找到父亲留下的录音带和失踪者衣物；阿荞承认姐姐阿莘也在名单上，两人建立脆弱信任。钩子：录音带里传出祖父沈鹤年的声音——“别让钟再走”。
4. 第4章《逆时针》：沈砚试着修复旧钟，旧钟突然逆时针转动，把他和阿荞引到废弃码头；两人发现潮汐洞入口和失踪者留下的物品，确认有人仍在洞里。钩子：潮水提前上涨封住洞口，阿荞为拉沈砚被落石砸伤脚踝。
5. 第5章《零点钟声》：沈砚利用钟楼机关与潮汐时间再次打开洞口，救出阿荞并找到父亲留下的账本证据，初步指认船厂老板贺其昌。钩子：旧钟恢复走动，沈砚翻到名单最后一页，看见自己的名字和明天的日期。
"""

CHAPTER_BLUEPRINTS = [
    {
        "chapter_no": 1,
        "title": "停摆的旧钟",
        "summary": "沈砚回雾港处理祖父遗物，夜探旧钟楼，发现停摆的旧钟里藏着失踪者名单。",
        "pov": "第三人称限知（沈砚）",
        "target_word_count": [900, 1200],
        "function_type": "推进章",
        "scenes": [
            {
                "scene_no": 1,
                "location": "雾港旧钟楼",
                "goal": "沈砚回港，夜里发现旧钟停在十一点四十七分，并在钟摆夹层发现 1998 年失踪者名单。",
                "conflict": "沈砚想尽快处理遗物离开，却被钟楼里不该出现的响动留下；他怀疑自己眼花，又无法忽视名单上祖父的批注。",
                "must_happen": [
                    "交代沈砚修钟匠身份和回港原因",
                    "旧钟停在十一点四十七分",
                    "在钟摆夹层找到写着失踪者名字的名单",
                    "无风夜里旧钟自鸣一声",
                ],
                "forbidden": ["不能解释旧钟与潮汐洞的全部机制", "不能让阿荞在本章正面出场"],
            }
        ],
        "character_arcs": [
            {
                "name": "沈砚",
                "emotion_start": "疲惫疏离",
                "emotion_end": "警觉不安",
                "decision": "决定暂缓离开，先查清名单和旧钟的关系",
            }
        ],
        "foreshadow_ops": [
            {"operation": "plant", "content": "旧钟停在十一点四十七分，与 1998 年船难时间有关"},
            {"operation": "plant", "content": "失踪者名单最下方新添的字：今晚"},
        ],
        "expected_state_changes": [
            {"type": "goal", "content": "沈砚从处理遗物转为调查旧钟与失踪名单"},
        ],
        "chapter_end_hook": "名单最下方有一行刚添上的墨迹：今晚。",
        "forbidden": ["不能让主角轻易修好旧钟", "不能出现超自然全知视角"],
    },
    {
        "chapter_no": 2,
        "title": "潮汐名单",
        "summary": "沈砚在祖父笔记和齿轮里找到旧船票，遇到守夜人阿荞，两人发现名单与潮汐夜有关。",
        "pov": "第三人称限知（沈砚）",
        "target_word_count": [900, 1200],
        "function_type": "推进章",
        "scenes": [
            {
                "scene_no": 1,
                "location": "旧钟楼工具间",
                "goal": "沈砚翻查祖父笔记，从齿轮里找到一张 1998 年旧船票，阿荞出现并认出名单格式。",
                "conflict": "阿荞不愿说明自己为何深夜出现在钟楼；沈砚既需要她提供港区线索，又无法完全信任她。",
                "must_happen": [
                    "找到祖父笔记与齿轮里的旧船票",
                    "阿荞出场并表明自己是灯塔守夜人",
                    "两人核对名单发现失踪日期都对应大潮夜",
                    "名单背面出现沈砚父亲沈泊舟的名字",
                ],
                "forbidden": ["不能让阿荞主动坦白姐姐失踪", "不能直接解释船难真相"],
            }
        ],
        "character_arcs": [
            {
                "name": "沈砚",
                "emotion_start": "警觉试探",
                "emotion_end": "震动但强作镇定",
                "decision": "决定与阿荞交换线索，继续查父亲与名单的关系",
            },
            {
                "name": "阿荞",
                "emotion_start": "防备疏离",
                "emotion_end": "动摇但仍隐瞒",
                "decision": "暂时与沈砚合作，不暴露姐姐的事",
            },
        ],
        "foreshadow_ops": [
            {"operation": "advance", "content": "旧钟停摆时间与潮汐夜相关"},
            {"operation": "plant", "content": "名单背面写着沈砚父亲沈泊舟的名字"},
        ],
        "expected_state_changes": [
            {"type": "relationship", "content": "沈砚与阿荞建立临时合作关系"},
        ],
        "chapter_end_hook": "名单背面写着沈砚父亲沈泊舟的名字。",
        "forbidden": ["不能让阿荞直接说出全部秘密", "不能提前揭示贺其昌"],
    },
    {
        "chapter_no": 3,
        "title": "灯塔下的空屋",
        "summary": "沈砚与阿荞进入灯塔下的旧仓库，找到父亲录音带和失踪者衣物，阿荞承认姐姐也在名单上。",
        "pov": "第三人称限知（沈砚）",
        "target_word_count": [900, 1200],
        "function_type": "转折章",
        "scenes": [
            {
                "scene_no": 1,
                "location": "灯塔下的旧仓库",
                "goal": "两人进入旧仓库，找到失踪者衣物、父亲留下的录音带；阿荞承认姐姐阿莘也在名单上。",
                "conflict": "沈砚追问阿荞为何隐瞒，阿荞担心沈砚会把她的姐姐当作线索而不是受害者；仓库外传来脚步声，迫使他们暂时停止争执。",
                "must_happen": [
                    "找到失踪者的衣物和编号箱",
                    "找到沈泊舟留下的录音带",
                    "阿荞承认姐姐阿莘在名单上",
                    "录音带里传出祖父沈鹤年的声音：别让钟再走",
                ],
                "forbidden": ["不能播放完整录音解释全部真相", "不能让人物轻易拿到账本证据"],
            }
        ],
        "character_arcs": [
            {
                "name": "沈砚",
                "emotion_start": "戒备",
                "emotion_end": "理解但更沉重",
                "decision": "决定相信阿荞一次，先听完录音带",
            },
            {
                "name": "阿荞",
                "emotion_start": "隐瞒与紧张",
                "emotion_end": "坦白后的疲惫",
                "decision": "说出姐姐失踪真相，与沈砚共享线索",
            },
        ],
        "foreshadow_ops": [
            {"operation": "advance", "content": "沈泊舟与旧钟、失踪者名单有关"},
            {"operation": "plant", "content": "祖父沈鹤年录音警告：别让钟再走"},
        ],
        "expected_state_changes": [
            {"type": "relationship", "content": "沈砚与阿荞的信任增加，但仍保留戒心"},
        ],
        "chapter_end_hook": "录音带里传出祖父沈鹤年的声音——别让钟再走。",
        "forbidden": ["不能揭露最终反派完整计划", "不能让录音带直接指向账本位置"],
    },
    {
        "chapter_no": 4,
        "title": "逆时针",
        "summary": "沈砚试着修复旧钟，旧钟逆时针转动，把两人引到废弃码头；他们发现潮汐洞入口，却被提前上涨的潮水困住。",
        "pov": "第三人称限知（沈砚）",
        "target_word_count": [900, 1200],
        "function_type": "高潮章",
        "scenes": [
            {
                "scene_no": 1,
                "location": "旧钟楼与废弃码头",
                "goal": "沈砚尝试修复旧钟，齿轮逆时针转动并指向码头；两人循线到废弃码头，发现潮汐洞入口与失踪者物品，确认洞内有人。",
                "conflict": "阿荞担心打草惊蛇，沈砚坚持靠近洞口；潮水提前上涨，阿荞为拉沈砚被落石砸伤脚踝。",
                "must_happen": [
                    "旧钟在沈砚操作下逆时针转动",
                    "两人到达废弃码头并发现潮汐洞入口",
                    "找到失踪者近期留下的物品，确认洞内有人",
                    "潮水提前上涨，阿荞受伤",
                ],
                "forbidden": ["不能让两人在本章进入洞内救出人", "不能让阿荞伤势轻松消失"],
            }
        ],
        "character_arcs": [
            {
                "name": "沈砚",
                "emotion_start": "急切尝试",
                "emotion_end": "冷静决断",
                "decision": "先退回高处找潮汐规律，准备下一次开洞救人",
            },
            {
                "name": "阿荞",
                "emotion_start": "谨慎",
                "emotion_end": "疼痛但克制",
                "decision": "把潮汐时间告诉沈砚，配合下一次行动",
            },
        ],
        "foreshadow_ops": [
            {"operation": "advance", "content": "旧钟指针与潮汐洞位置有关"},
            {"operation": "plant", "content": "潮汐洞入口需要利用旧钟机关与潮汐间隙才能安全打开"},
        ],
        "expected_state_changes": [
            {"type": "state", "content": "阿荞脚踝受伤，行动受限"},
            {"type": "goal", "content": "沈砚决定在下一次零点潮汐打开洞口"},
        ],
        "chapter_end_hook": "潮水封住洞口，阿荞的脚踝被落石压住，两人被困在码头。",
        "forbidden": ["不能让反派在本章正面出现", "不能提前解决潮汐洞机关"],
    },
    {
        "chapter_no": 5,
        "title": "零点钟声",
        "summary": "沈砚利用旧钟机关与潮汐时间打开洞口，救出阿荞并找到父亲留下的账本证据，初步指认贺其昌；名单最后一页却出现沈砚自己的名字。",
        "pov": "第三人称限知（沈砚）",
        "target_word_count": [900, 1200],
        "function_type": "转折章",
        "scenes": [
            {
                "scene_no": 1,
                "location": "旧钟楼与潮汐洞入口",
                "goal": "沈砚利用祖父笔记和旧钟机关，在零点钟声后打开洞口，救出阿荞，并找到沈泊舟藏在洞内的账本证据，证据指向船厂老板贺其昌。",
                "conflict": "零点钟声会惊动港区的人；沈砚必须在潮水回涨前把阿荞带出洞口，并决定先带哪份证据离开。",
                "must_happen": [
                    "旧钟在零点敲响并驱动洞口机关",
                    "沈砚救出阿荞",
                    "找到沈泊舟留下的账本，证据初步指向贺其昌",
                    "名单最后一页出现沈砚的名字和明天的日期",
                ],
                "forbidden": ["不能在本章抓住或审问贺其昌", "不能让全部谜团解释完"],
            }
        ],
        "character_arcs": [
            {
                "name": "沈砚",
                "emotion_start": "紧张专注",
                "emotion_end": "救出人后的短暂松弛转为震惊",
                "decision": "逃离钟楼后公开部分证据，同时追查自己为何出现在名单上",
            },
            {
                "name": "阿荞",
                "emotion_start": "疼痛虚弱",
                "emotion_end": "脱险后的坚定",
                "decision": "带着姐姐的线索继续与沈砚合作",
            },
        ],
        "foreshadow_ops": [
            {"operation": "payoff", "content": "旧钟机关与零点潮汐打开潮汐洞入口"},
            {"operation": "plant", "content": "名单最后一页出现沈砚自己的名字和明天日期"},
        ],
        "expected_state_changes": [
            {"type": "goal", "content": "沈砚从查旧案转为追查贺其昌并弄清自己为何被列入名单"},
            {"type": "relationship", "content": "沈砚与阿荞成为更稳固的同盟"},
        ],
        "chapter_end_hook": "旧钟恢复走动，名单最后一页赫然写着沈砚的名字和明天的日期。",
        "forbidden": ["不能彻底扳倒贺其昌", "不能解释名单为何预测明天"],
    },
]

RECAPS = {
    1: "沈砚回雾港处理祖父遗物，在旧钟楼发现停在十一点四十七分的旧钟与 1998 年失踪者名单；无风夜里旧钟自鸣，名单最下方新添了“今晚”二字。",
    2: "沈砚在祖父笔记和齿轮里找到 1998 年旧船票，与灯塔守夜人阿荞核对名单，发现失踪日期都对应大潮夜；名单背面写着父亲沈泊舟的名字。",
    3: "沈砚与阿荞进入灯塔下的旧仓库，找到失踪者衣物和沈泊舟留下的录音带；阿荞承认姐姐阿莘也在名单上，录音带里传出祖父沈鹤年的声音“别让钟再走”。",
    4: "沈砚修复旧钟时齿轮逆时针转动，两人被引到废弃码头，发现潮汐洞入口和失踪者近期物品；潮水提前上涨，阿荞为拉沈砚被落石砸伤脚踝。",
    5: "沈砚利用祖父笔记和旧钟机关在零点钟声后打开洞口，救出阿荞并找到指向贺其昌的账本证据；旧钟恢复走动，名单最后一页出现沈砚自己的名字和明天的日期。",
}


def chapter_final_passed(entry: dict) -> bool:
    auto = entry.get("auto_fix") or {}
    if auto:
        final_review = auto.get("final_review") or {}
        if final_review.get("passed") is not None:
            return bool(final_review.get("passed"))
    review = entry.get("review") or {}
    return bool(review.get("passed"))


def compute_metrics(data: dict) -> dict:
    chapters = data.get("chapters") or []
    written = [c for c in chapters if c.get("draft_http") == 200]
    passed = [c for c in written if chapter_final_passed(c)]
    fix_rounds = [
        int((c.get("auto_fix") or {}).get("fix_count") or 0) for c in written
    ]
    durations = [
        float(c.get("draft_seconds") or 0)
        + float(c.get("review_seconds") or 0)
        + float(c.get("auto_fix_seconds") or 0)
        for c in written
    ]
    reverted = sum(1 for c in written if (c.get("auto_fix") or {}).get("reverted"))
    precheck_short = sum(
        int((c.get("auto_fix") or {}).get("precheck_short_circuit_count") or 0)
        + (1 if (c.get("review") or {}).get("skipped_model_review") else 0)
        for c in written
    )
    targeted = sum(
        int((c.get("auto_fix") or {}).get("targeted_fix_count") or 0) for c in written
    )
    totals = data.get("totals") or {}
    total_tokens = int(totals.get("total_tokens") or 0)
    total_duration = round(sum(durations), 2)
    return {
        "chapters_total": len(chapters[: int(data.get("limit") or len(chapters))]),
        "chapters_written": len(written),
        "chapters_passed": len(passed),
        "pass_rate": round(len(passed) / len(written), 4) if written else 0.0,
        "total_fix_rounds": sum(fix_rounds),
        "avg_fix_rounds": round(sum(fix_rounds) / len(written), 2) if written else 0.0,
        "total_tokens": total_tokens,
        "avg_tokens_per_chapter": round(total_tokens / len(written), 1) if written else 0.0,
        "total_duration_seconds": total_duration,
        "avg_duration_seconds": round(total_duration / len(written), 2) if written else 0.0,
        "reverted_count": reverted,
        "revert_rate": round(reverted / len(written), 4) if written else 0.0,
        "precheck_short_circuit_count": precheck_short,
        "targeted_fix_count": targeted,
        "trace_count": int(totals.get("trace_count") or 0),
        "trace_errors": len(totals.get("errors") or []),
    }


def compare_metrics(metrics: dict, baseline_path: str) -> dict:
    path = Path(baseline_path)
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    baseline_data = json.loads(path.read_text(encoding="utf-8"))
    baseline_metrics = baseline_data.get("metrics") or compute_metrics(baseline_data)
    directions = {
        "pass_rate": "higher",
        "chapters_passed": "higher",
        "avg_fix_rounds": "lower",
        "total_fix_rounds": "lower",
        "total_tokens": "lower",
        "avg_tokens_per_chapter": "lower",
        "total_duration_seconds": "lower",
        "avg_duration_seconds": "lower",
        "revert_rate": "lower",
        "reverted_count": "lower",
        "trace_errors": "lower",
    }
    deltas: dict[str, float] = {}
    improved: dict[str, bool | None] = {}
    for key, direction in directions.items():
        current = metrics.get(key)
        base = baseline_metrics.get(key)
        if not isinstance(current, (int, float)) or not isinstance(base, (int, float)):
            continue
        delta = round(float(current) - float(base), 4)
        deltas[key] = delta
        improved[key] = (delta > 0) if direction == "higher" else (delta < 0) if delta != 0 else False
    return {
        "baseline_path": str(path),
        "baseline_finished_at": baseline_data.get("finished_at"),
        "baseline_metrics": baseline_metrics,
        "current_metrics": metrics,
        "delta": deltas,
        "improved": improved,
    }


def main() -> None:
    save_summary()
    log(f"准备启动真实写作试点：limit={args.limit} db={DB_PATH}")

    from fastapi.testclient import TestClient
    from sqlmodel import Session, func, select

    from app.database import engine
    from app.main import app
    from app.models import ModelTrace, Outline

    with TestClient(app) as client:
        status_resp = client.get("/api/model/status")
        assert status_resp.status_code == 200, status_resp.text
        status = status_resp.json()
        summary["model_status"] = {
            "configured": status.get("configured"),
            "base_url": status.get("base_url"),
            "model": status.get("model"),
            "timeout": status.get("timeout"),
            "reasoning_effort": status.get("reasoning_effort"),
            "env_overrides": status.get("env_overrides"),
        }
        save_summary()
        log(f"模型状态：configured={status.get('configured')} model={status.get('model')} base_url={status.get('base_url')}")
        assert status.get("configured"), "真实模型未配置（检查本机 .env）"

        project_resp = client.post(
            "/api/projects",
            json={
                "title": "雾港旧钟（真实写作试点）",
                "genre": "悬疑",
                "sub_genre": "小镇悬疑",
                "logline": "修钟匠沈砚回港处理祖父遗物，发现每逢大潮午夜停摆的旧钟会指向失踪者最后出现的位置。",
                "style_guide": "克制冷静的第三人称限知；短句与具体动作、声音、触感细节优先；不堆砌形容词；每章 900-1200 字，严格按蓝图场景推进，章末保留钩子，不提前解释谜底。",
                "chapter_target_words": 1000,
                "target_words": 9000,
            },
        )
        assert project_resp.status_code == 201, project_resp.text
        project_id = project_resp.json()["id"]
        summary["project_id"] = project_id
        save_summary()
        log(f"项目已创建：{project_id}")

        with Session(engine) as session:
            session.add(
                Outline(
                    project_id=project_id,
                    level="L1",
                    version_no=1,
                    title="《雾港旧钟》L1 总纲",
                    content_md=L1_MD,
                    status="approved",
                    locked=True,
                    source="manual",
                )
            )
            session.add(
                Outline(
                    project_id=project_id,
                    level="L2",
                    version_no=1,
                    title="《雾港旧钟》L2 卷纲",
                    content_md=L2_MD,
                    status="approved",
                    locked=True,
                    source="manual",
                )
            )
            session.commit()
        log("已写入人工批准 L1/L2 大纲")

        chapters = []
        for blueprint in CHAPTER_BLUEPRINTS:
            chapter_resp = client.post(
                f"/api/chapters/project/{project_id}",
                json={
                    "chapter_no": blueprint["chapter_no"],
                    "title": blueprint["title"],
                    "target_words": 1000,
                },
            )
            assert chapter_resp.status_code == 201, chapter_resp.text
            chapter_id = chapter_resp.json()["id"]
            put_bp = client.put(
                f"/api/chapters/{chapter_id}/blueprint",
                json={"blueprint": blueprint},
            )
            assert put_bp.status_code == 200, put_bp.text
            approve_bp = client.post(f"/api/chapters/{chapter_id}/blueprint/approve")
            assert approve_bp.status_code == 200, approve_bp.text
            chapters.append(
                {
                    "chapter_id": chapter_id,
                    "chapter_no": blueprint["chapter_no"],
                    "title": blueprint["title"],
                    "target_range": blueprint["target_word_count"],
                }
            )
        log(f"已创建并批准 {len(chapters)} 章蓝图")
        summary["blueprints_ready"] = len(chapters)
        save_summary()

        auto_fix_used = 0
        for info in chapters[: args.limit]:
            chapter_id = info["chapter_id"]
            no = info["chapter_no"]
            entry = {
                "chapter_no": no,
                "title": info["title"],
                "chapter_id": chapter_id,
                "target_range": info["target_range"],
            }
            summary["chapters"].append(entry)
            save_summary()
            log(f"=== 第{no}章《{info['title']}》开始正文生成 ===")
            try:
                started = time.perf_counter()
                draft_resp = client.post(f"/api/chapters/{chapter_id}/draft/stream")
                elapsed = round(time.perf_counter() - started, 2)
                entry["draft_http"] = draft_resp.status_code
                entry["draft_seconds"] = elapsed
                draft_events = parse_sse(draft_resp.text)
                draft_done = done_payload(draft_events)
                entry["draft_event_names"] = [name for name, _ in draft_events if name != "delta"]
                entry["draft_done"] = {k: draft_done.get(k) for k in ("message", "version_id", "word_count", "chapter_id") if k in draft_done}
                if draft_resp.status_code != 200:
                    entry["draft_error"] = draft_resp.text[:400]
                    save_summary()
                    log(f"第{no}章正文生成失败 HTTP {draft_resp.status_code}: {entry['draft_error']}")
                    continue
                content_resp = client.get(f"/api/chapters/{chapter_id}/content")
                content_text = content_resp.json().get("content_md", "") if content_resp.status_code == 200 else ""
                entry["draft_word_stats"] = word_stats(content_text)
                entry["draft_content_word_count"] = content_resp.json().get("word_count") if content_resp.status_code == 200 else None
                entry["draft_excerpt_head"] = content_text[:140]
                entry["draft_excerpt_tail"] = content_text[-140:]
                upper = info["target_range"][1]
                entry["draft_over_target_chars"] = max(0, entry["draft_word_stats"]["chars_no_space"] - upper)
                save_summary()
                log(
                    f"第{no}章正文完成：{elapsed}s，非空白字符={entry['draft_word_stats']['chars_no_space']}，"
                    f"目标={info['target_range']}，超出上限={entry['draft_over_target_chars']}"
                )

                started = time.perf_counter()
                review_resp = client.post(f"/api/chapters/{chapter_id}/review")
                review_elapsed = round(time.perf_counter() - started, 2)
                entry["review_http"] = review_resp.status_code
                entry["review_seconds"] = review_elapsed
                review_data = {}
                if review_resp.status_code == 200:
                    review_data = review_resp.json()
                    issues = review_data.get("issues") or []
                    entry["review"] = {
                        "score": review_data.get("score"),
                        "passed": review_data.get("passed"),
                        "model_name": review_data.get("model_name"),
                        "skipped_model_review": review_data.get("skipped_model_review"),
                        "issue_count": len(issues),
                        "severity_counts": dict(Counter(str(i.get("severity")) for i in issues)),
                        "categories": dict(Counter(str(i.get("category")) for i in issues)),
                        "summary": str(review_data.get("summary") or "")[:300],
                    }
                    log(
                        f"第{no}章审稿完成：{review_elapsed}s，score={review_data.get('score')}，passed={review_data.get('passed')}，"
                        f"issues={len(issues)} {entry['review']['severity_counts']}"
                    )
                else:
                    entry["review_error"] = review_resp.text[:400]
                    log(f"第{no}章审稿失败 HTTP {review_resp.status_code}: {entry['review_error']}")
                save_summary()

                # 对未通过的前两章执行 1 轮自动修复，观察修复耗时与扩写情况。
                should_auto_fix = (
                    auto_fix_used < args.auto_fix_count
                    and review_resp.status_code == 200
                    and not review_data.get("passed")
                )
                if should_auto_fix:
                    auto_fix_used += 1
                    before_stats = entry["draft_word_stats"]
                    log(f"第{no}章开始 {args.max_fix_rounds} 轮自动修复（fix_scope=blocker_major）...")
                    started = time.perf_counter()
                    auto_resp = client.post(
                        f"/api/chapters/{chapter_id}/auto-fix/stream",
                        params={"max_fix_rounds": args.max_fix_rounds, "fix_scope": "blocker_major"},
                    )
                    auto_elapsed = round(time.perf_counter() - started, 2)
                    entry["auto_fix_http"] = auto_resp.status_code
                    entry["auto_fix_seconds"] = auto_elapsed
                    if auto_resp.status_code == 200:
                        auto_events = parse_sse(auto_resp.text)
                        auto_done = done_payload(auto_events)
                        auto_errors = [data for name, data in auto_events if name == "error"]
                        auto_reviews = [data for name, data in auto_events if name == "review"]
                        final_review = auto_reviews[-1] if auto_reviews else {}
                        skipped_model_reviews = sum(
                            1 for item in auto_reviews if isinstance(item, dict) and item.get("skipped_model_review")
                        )
                        targeted_applied = sum(
                            1 for name, _ in auto_events if name == "fix_targeted_applied"
                        )
                        recheck_events = [
                            data for name, data in auto_events if name == "fix_recheck"
                        ]
                        fixed_resp = client.get(f"/api/chapters/{chapter_id}/content")
                        fixed_text = fixed_resp.json().get("content_md", "") if fixed_resp.status_code == 200 else ""
                        after_stats = word_stats(fixed_text)
                        issues = final_review.get("issues") if isinstance(final_review, dict) else []
                        entry["auto_fix"] = {
                            "event_names": [name for name, _ in auto_events if name not in {"delta"}],
                            "done_reason": auto_done.get("reason"),
                            "fix_count": auto_done.get("fix_count"),
                            "round_no": auto_done.get("round_no"),
                            "unresolved_issue_count": auto_done.get("unresolved_issue_count"),
                            "unresolved_blocking_count": auto_done.get("unresolved_blocking_count"),
                            "stalled": auto_done.get("stalled"),
                            "needs_attention": auto_done.get("needs_attention"),
                            "reverted": bool(auto_done.get("reverted")),
                            "reverted_to_version_no": auto_done.get("reverted_to_version_no"),
                            "precheck_short_circuit_count": skipped_model_reviews,
                            "targeted_fix_count": targeted_applied,
                            "recheck_event_count": len(recheck_events),
                            "last_issue_closure": (
                                recheck_events[-1].get("issue_closure")
                                if recheck_events and isinstance(recheck_events[-1], dict)
                                else None
                            ),
                            "message": str(auto_done.get("message") or "")[:300],
                            "errors": [
                                str(item.get("message") or item.get("error") or item)[:300]
                                if isinstance(item, dict)
                                else str(item)[:300]
                                for item in auto_errors
                            ],
                            "final_review": {
                                "score": final_review.get("score") if isinstance(final_review, dict) else None,
                                "passed": final_review.get("passed") if isinstance(final_review, dict) else None,
                                "model_name": final_review.get("model_name") if isinstance(final_review, dict) else None,
                                "skipped_model_review": final_review.get("skipped_model_review") if isinstance(final_review, dict) else None,
                                "issue_count": len(issues or []) if isinstance(final_review, dict) else None,
                                "severity_counts": dict(Counter(str(i.get("severity")) for i in issues or [])) if isinstance(final_review, dict) else {},
                            },
                            "words_before": before_stats,
                            "words_after": after_stats,
                            "delta_chars_no_space": after_stats["chars_no_space"] - before_stats["chars_no_space"],
                            "after_over_target_chars": max(0, after_stats["chars_no_space"] - upper),
                        }
                        entry["final_word_stats"] = after_stats
                        entry["final_excerpt_head"] = fixed_text[:140]
                        entry["final_excerpt_tail"] = fixed_text[-140:]
                        save_summary()
                        log(
                            f"第{no}章自动修复完成：{auto_elapsed}s，reason={entry['auto_fix']['done_reason']}，"
                            f"fix_count={entry['auto_fix']['fix_count']}，"
                            f"字符 {before_stats['chars_no_space']}→{after_stats['chars_no_space']}，"
                            f"修复后评分={entry['auto_fix']['final_review']['score']}，"
                            f"超出上限={entry['auto_fix']['after_over_target_chars']}"
                        )
                    else:
                        entry["auto_fix_error"] = auto_resp.text[:400]
                        log(f"第{no}章自动修复失败 HTTP {auto_resp.status_code}: {entry['auto_fix_error']}")
                else:
                    entry["final_word_stats"] = entry["draft_word_stats"]
                save_summary()

                recap_resp = client.patch(
                    f"/api/chapters/{chapter_id}",
                    json={"recap": RECAPS.get(no, "")},
                )
                entry["recap_saved"] = recap_resp.status_code == 200
                if recap_resp.status_code != 200:
                    entry["recap_error"] = recap_resp.text[:200]
                save_summary()
            except Exception as exc:  # noqa: BLE001
                entry["exception"] = f"{type(exc).__name__}: {exc}"
                entry["traceback"] = traceback.format_exc()[-1200:]
                summary["errors"].append({"chapter_no": no, "error": entry["exception"]})
                save_summary()
                log(f"第{no}章出现异常：{entry['exception']}")
                log(entry["traceback"])

        # 汇总模型 Trace。
        with Session(engine) as session:
            traces = session.exec(select(ModelTrace).where(ModelTrace.project_id == project_id)).all()
            by_agent = Counter(t.agent_name for t in traces)
            status_counts = Counter(t.status for t in traces)
            latencies = [t.latency_ms / 1000.0 for t in traces if t.latency_ms]
            input_tokens = sum(t.input_tokens or 0 for t in traces)
            output_tokens = sum(t.output_tokens or 0 for t in traces)
            errors = [
                {"agent": t.agent_name, "status": t.status, "error": (t.error_message or "")[:200]}
                for t in traces
                if t.status != "success"
            ]
            summary["totals"] = {
                "trace_count": len(traces),
                "trace_status": dict(status_counts),
                "trace_by_agent": dict(by_agent),
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
                "sum_latency_seconds": round(sum(latencies), 2),
                "avg_latency_seconds": round(sum(latencies) / len(latencies), 2) if latencies else 0,
                "max_latency_seconds": round(max(latencies), 2) if latencies else 0,
                "errors": errors,
            }
        log(f"模型调用汇总：{json.dumps(summary['totals'], ensure_ascii=False)}")

        # 导出最终章节文本供人工抽检。
        md_parts = []
        for info in chapters[: args.limit]:
            content_resp = client.get(f"/api/chapters/{info['chapter_id']}/content")
            if content_resp.status_code == 200:
                text = content_resp.json().get("content_md", "")
                md_parts.append(f"# 第{info['chapter_no']}章 {info['title']}\n\n{text}\n")
        CHAPTERS_MD.write_text("\n".join(md_parts), encoding="utf-8")

        summary["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        summary["chapters_written"] = sum(
            1 for c in summary["chapters"] if c.get("draft_http") == 200
        )
        summary["auto_fix_executed"] = auto_fix_used
        summary["metrics"] = compute_metrics(summary)
        summary["evaluated_limit"] = args.limit
        if args.baseline:
            try:
                summary["baseline_comparison"] = compare_metrics(
                    summary["metrics"], args.baseline
                )
            except Exception as exc:  # noqa: BLE001 - 基线对比失败不影响本次评估结果
                summary["baseline_comparison"] = {
                    "baseline_path": args.baseline,
                    "error": f"{type(exc).__name__}: {exc}",
                }
        save_summary()
        log(f"EVAL_METRICS {json.dumps(summary['metrics'], ensure_ascii=False)}")
        if summary.get("baseline_comparison"):
            log(f"EVAL_BASELINE {json.dumps(summary['baseline_comparison'].get('delta') or summary['baseline_comparison'], ensure_ascii=False)}")
        log(f"PILOT_DONE chapters_written={summary['chapters_written']} auto_fix_executed={auto_fix_used}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        summary["fatal_error"] = f"{type(exc).__name__}: {exc}"
        summary["traceback"] = traceback.format_exc()[-2000:]
        save_summary()
        log(f"PILOT_FATAL {summary['fatal_error']}")
        log(summary["traceback"])
        raise
    finally:
        progress_fh.close()