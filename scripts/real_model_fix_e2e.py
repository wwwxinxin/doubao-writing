"""对真实模型端到端测试产出的第 1 章继续验证：章节回顾、自动审稿修复、复审。

读取 C:/Users/wwx/AppData/Local/Temp/doubao_e2e_report.json 里的 chapter_id。
"""

from __future__ import annotations

import asyncio
import json
import sys
import time

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8899").rstrip("/")
REPORT = r"C:\Users\wwx\AppData\Local\Temp\doubao_e2e_report.json"
TIMEOUT = httpx.Timeout(600.0, connect=10.0)


async def stream_sse(client: httpx.AsyncClient, path: str):
    events = []
    stats = {"started": time.perf_counter(), "ttft": None, "deltas": 0, "chars": 0, "terminal": None}
    current = "message"
    async with client.stream("POST", f"{BASE}{path}") as resp:
        if resp.status_code >= 400:
            raise RuntimeError(f"POST {path} -> {resp.status_code}: {(await resp.aread())[:400]!r}")
        async for line in resp.aiter_lines():
            if line.startswith("event:"):
                current = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                try:
                    data = json.loads(line.split(":", 1)[1].strip())
                except json.JSONDecodeError:
                    data = {}
                if current == "delta":
                    stats["deltas"] += 1
                    stats["chars"] += len(data.get("text", ""))
                    if stats["ttft"] is None:
                        stats["ttft"] = int((time.perf_counter() - stats["started"]) * 1000)
                if current in {"done", "error", "cancelled", "end"}:
                    stats["terminal"] = current
                events.append((current, data))
    stats["total"] = time.perf_counter() - stats["started"]
    return events, stats


async def main() -> None:
    with open(REPORT, encoding="utf-8") as fh:
        report = json.load(fh)
    cid = report["chapter_id"]
    pid = report["project_id"]

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        print("== 1. AI 生成章节回顾 ==")
        t = time.perf_counter()
        r = await client.post(f"{BASE}/api/chapters/{cid}/recap/generate")
        print("status", r.status_code, f"{time.perf_counter() - t:.2f}s")
        if r.status_code >= 400:
            print(r.text[:400])
        else:
            data = r.json()
            print("keys:", list(data.keys()), "| recap:", str(data.get("recap") or data)[:120].replace("\n", " "))
            if data.get("recap"):
                saved = await client.patch(f"{BASE}/api/chapters/{cid}", json={"recap": data["recap"]})
                print("save recap:", saved.status_code)

        print("\n== 2. 自动审稿修复（最多 1 轮，阻断+重要） ==")
        events, stats = await stream_sse(client, f"/api/chapters/{cid}/auto-fix/stream?max_fix_rounds=1&fix_scope=blocker_major")
        print(
            f"total={stats['total']:.2f}s ttft={stats['ttft']}ms deltas={stats['deltas']} chars={stats['chars']} terminal={stats['terminal']}"
        )
        kinds = [e for e, _ in events if e != "delta"]
        print("event sequence:", kinds)
        for name, data in events:
            if name == "error":
                print("ERROR:", data)
            if name == "done":
                print("done:", {k: data.get(k) for k in ("version_no", "word_count", "rounds", "passed", "score") if k in data})

        print("\n== 3. 复审当前正文 ==")
        t = time.perf_counter()
        r = await client.post(f"{BASE}/api/chapters/{cid}/review")
        print("status", r.status_code, f"{time.perf_counter() - t:.2f}s")
        if r.status_code >= 400:
            print(r.text[:400])
        else:
            review = r.json()
            print("score:", review.get("score"), "passed:", review.get("passed"), "issues:", len(review.get("issues") or []))
            for issue in (review.get("issues") or [])[:3]:
                print(" -", issue.get("severity"), issue.get("category"), str(issue.get("description") or "")[:80])

        print("\n== 4. 审稿后再次提取事实（已存在应去重） ==")
        t = time.perf_counter()
        r = await client.post(f"{BASE}/api/chapters/{cid}/facts/extract")
        print("status", r.status_code, f"{time.perf_counter() - t:.2f}s", "facts:", len(r.json()) if r.status_code < 400 else r.text[:300])

        print("\n== 5. 项目导出（JSON / Markdown） ==")
        for fmt in ("json", "markdown"):
            t = time.perf_counter()
            r = await client.get(f"{BASE}/api/projects/{pid}/export?format={fmt}")
            print(fmt, r.status_code, f"{time.perf_counter() - t:.2f}s", "bytes:", len(r.content))

        print("\n== 6. 项目备份重导入 ==")
        export = await client.get(f"{BASE}/api/projects/{pid}/export?format=json")
        backup = export.json()
        payload_bytes = json.dumps(backup, ensure_ascii=False).encode("utf-8")
        t = time.perf_counter()
        r = await client.post(
            f"{BASE}/api/projects/import",
            files={"file": ("backup.json", payload_bytes, "application/json")},
        )
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text
        print("import:", r.status_code, f"{time.perf_counter() - t:.2f}s", str(body)[:200])


if __name__ == "__main__":
    asyncio.run(main())