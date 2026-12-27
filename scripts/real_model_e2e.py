"""真实模型端到端冒烟测试。

使用临时数据库启动的服务（默认 http://127.0.0.1:8899）跑：
建项目 → L1 → L2 → 章节规划 → 蓝图 → 流式正文 → 审稿 → 事实提取 → AI 反向拆书。

用法：
    .venv\\Scripts\\python.exe -u scripts\\real_model_e2e.py [base_url]
"""

from __future__ import annotations

import asyncio
import json
import sys
import time

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8899").rstrip("/")
TIMEOUT = httpx.Timeout(600.0, connect=10.0)


def section(title: str) -> None:
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


async def post(client: httpx.AsyncClient, path: str, payload: dict | None = None):
    started = time.perf_counter()
    resp = await client.post(f"{BASE}{path}", json=payload) if payload is not None else await client.post(f"{BASE}{path}")
    elapsed = time.perf_counter() - started
    if resp.status_code >= 400:
        raise RuntimeError(f"POST {path} -> {resp.status_code}: {resp.text[:500]}")
    return resp.json(), elapsed


async def get(client: httpx.AsyncClient, path: str):
    resp = await client.get(f"{BASE}{path}")
    if resp.status_code >= 400:
        raise RuntimeError(f"GET {path} -> {resp.status_code}: {resp.text[:500]}")
    return resp.json()


async def stream_sse(client: httpx.AsyncClient, path: str, **kwargs):
    """读取 SSE，返回 (events, stats)。"""
    events: list[tuple[str, dict]] = []
    stats = {
        "started_at": time.perf_counter(),
        "first_event_ms": None,
        "first_delta_ms": None,
        "deltas": 0,
        "chars": 0,
        "finished_at": None,
        "terminal": None,
    }
    current_event = "message"
    async with client.stream("POST", f"{BASE}{path}", **kwargs) as resp:
        if resp.status_code >= 400:
            body = await resp.aread()
            raise RuntimeError(f"POST {path} -> {resp.status_code}: {body[:500]!r}")
        async for line in resp.aiter_lines():
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                raw = line.split(":", 1)[1].strip()
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    data = {"raw": raw}
                now = time.perf_counter() - stats["started_at"]
                if stats["first_event_ms"] is None:
                    stats["first_event_ms"] = int(now * 1000)
                if current_event == "delta":
                    stats["deltas"] += 1
                    stats["chars"] += len(data.get("text", ""))
                    if stats["first_delta_ms"] is None:
                        stats["first_delta_ms"] = int(now * 1000)
                if current_event in {"done", "cancelled", "error", "end"}:
                    stats["terminal"] = current_event
                events.append((current_event, data))
    stats["finished_at"] = time.perf_counter() - stats["started_at"]
    return events, stats


async def wait_job(client: httpx.AsyncClient, job_id: str, timeout: float = 420.0) -> dict:
    started = time.perf_counter()
    while time.perf_counter() - started < timeout:
        job = await get(client, f"/api/jobs/{job_id}")
        if job.get("status") in {"succeeded", "failed", "cancelled", "interrupted"}:
            return job
        await asyncio.sleep(1.0)
    raise TimeoutError(f"job {job_id} 超过 {timeout}s 未结束")


async def main() -> None:
    summary: dict = {"base": BASE, "steps": []}

    def record(name: str, elapsed: float, **extra) -> None:
        item = {"step": name, "seconds": round(elapsed, 2), **extra}
        summary["steps"].append(item)
        print(f"[OK] {name}: {elapsed:.2f}s {extra if extra else ''}")

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        section("0. 服务与模型状态")
        status = await get(client, "/api/model/status")
        print("model:", status.get("model"), "| configured:", status.get("configured"), "| base:", status.get("base_url"))
        if not status.get("configured"):
            raise RuntimeError("模型未配置")
        health, _ = await post(client, "/api/model/test")
        print("model test:", health.get("ok"), "reply:", health.get("reply"))

        section("1. 创建测试项目")
        project, elapsed = await post(
            client,
            "/api/projects",
            {
                "title": "雾港来信（真实模型测试）",
                "genre": "悬疑",
                "logline": "灯塔看守人周砚收到十年前失踪姐姐寄来的信，信上只有一句：别让雾靠岸。",
            },
        )
        pid = project["id"]
        record("创建项目", elapsed, id=pid)

        section("2. 生成并批准 L1 总纲")
        l1, elapsed = await post(client, f"/api/outlines/project/{pid}/generate-l1", {"instruction": "悬疑氛围浓，三幕结构清晰。"})
        record("生成 L1 总纲", elapsed, chars=len(l1.get("content_md") or ""), title=l1.get("title"))
        approved, elapsed = await post(client, f"/api/outlines/{l1['id']}/approve")
        record("批准 L1", elapsed, status=approved.get("status"))

        section("3. 生成并批准 L2 卷纲")
        l2, elapsed = await post(client, f"/api/outlines/project/{pid}/generate-l2", {"instruction": "单卷，12 章。"})
        record("生成 L2 卷纲", elapsed, chars=len(l2.get("content_md") or ""), title=l2.get("title"))
        approved, elapsed = await post(client, f"/api/outlines/{l2['id']}/approve")
        record("批准 L2", elapsed, status=approved.get("status"))

        section("4. 生成章节规划（3 章）")
        plan, elapsed = await post(
            client,
            f"/api/outlines/project/{pid}/generate-chapter-plan",
            {"chapter_count": 3, "instruction": "只规划前 3 章，节奏紧凑。"},
        )
        record(
            "生成章节规划",
            elapsed,
            created=plan.get("created"),
            updated=plan.get("updated"),
            chars=len((plan.get("outline") or {}).get("content_md") or ""),
        )
        chapters = await get(client, f"/api/chapters/project/{pid}")
        print("chapters:", [(c["chapter_no"], c["title"]) for c in chapters])
        if not chapters:
            raise RuntimeError("章节规划没有生成章节")

        chapter = chapters[0]
        cid = chapter["id"]

        section("5. 生成并批准第 1 章施工蓝图")
        job, elapsed = await post(client, f"/api/chapters/{cid}/blueprint/generate")
        record("提交蓝图任务", elapsed, job_id=job.get("id"))
        finished = await wait_job(client, job["id"])
        print("blueprint job:", finished.get("status"), finished.get("error_message"))
        if finished.get("status") != "succeeded":
            raise RuntimeError(f"蓝图任务失败：{finished.get('error_message')}")
        bp = await get(client, f"/api/chapters/{cid}/blueprint")
        print("blueprint keys:", list((bp.get("blueprint") or {}).keys()))
        approved_bp, elapsed = await post(client, f"/api/chapters/{cid}/blueprint/approve")
        record("批准蓝图", elapsed, blueprint_status=approved_bp.get("blueprint_status"))

        section("6. 流式生成第 1 章正文")
        events, stats = await stream_sse(client, f"/api/chapters/{cid}/draft/stream")
        terminal = next((d for e, d in events if e in {"done", "error", "cancelled"}), {})
        errors = [d for e, d in events if e == "error"]
        print(
            "stream:",
            f"first_event={stats['first_event_ms']}ms",
            f"TTFT(首字)={stats['first_delta_ms']}ms",
            f"total={stats['finished_at']:.2f}s",
            f"deltas={stats['deltas']}",
            f"chars={stats['chars']}",
            f"chars/s={stats['chars'] / max(stats['finished_at'], 0.001):.1f}",
        )
        record(
            "流式生成正文",
            stats["finished_at"],
            ttft_ms=stats["first_delta_ms"],
            chars=stats["chars"],
        )
        if errors:
            raise RuntimeError(f"正文生成报错：{errors[0]}")
        print("done payload:", {k: terminal.get(k) for k in ("version_id", "version_no", "word_count")})
        content = await get(client, f"/api/chapters/{cid}/content")
        text = content.get("content_md") or ""
        print("saved draft chars:", len(text), "| head:", text[:90].replace("\n", " "))

        section("7. 审稿")
        review, elapsed = await post(client, f"/api/chapters/{cid}/review")
        record(
            "审稿",
            elapsed,
            score=review.get("score"),
            passed=review.get("passed"),
            issues=len(review.get("issues") or []),
        )
        print("review summary:", (review.get("summary") or "")[:160])

        section("8. 提取事实")
        facts, elapsed = await post(client, f"/api/chapters/{cid}/facts/extract")
        record("提取事实", elapsed, count=len(facts or []))
        for fact in (facts or [])[:4]:
            print(" -", fact.get("event_type"), "|", fact.get("entity_name"), "|", (fact.get("content") or "")[:60])

        section("9. AI 反向拆书")
        started = time.perf_counter()
        reverse, elapsed = await post(client, f"/api/projects/{pid}/reverse-analysis/generate")
        record("AI 反向拆书", elapsed, chars=len(reverse.get("markdown") or ""), title=reverse.get("title"))
        print("report head:", (reverse.get("markdown") or "")[:120].replace("\n", " "))

        section("完成")
        report_path = r"C:\Users\wwx\AppData\Local\Temp\doubao_e2e_report.json"
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump({"summary": summary, "project_id": pid, "chapter_id": cid}, fh, ensure_ascii=False, indent=2)
        print("report saved:", report_path)


if __name__ == "__main__":
    asyncio.run(main())