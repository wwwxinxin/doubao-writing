"""黄金评估集：离线、可复现地评估审稿归一化/去重与自动修复收敛策略。

用法：
    python scripts/run_golden_eval.py              # 人类可读报告
    python scripts/run_golden_eval.py --json       # JSON 输出（CI / 脚本调用）

评估集数据在 scripts/golden_eval_cases.json；只做确定性规则评估，不调用真实模型，
因此不会产生任何 API Key 外发、费用或波动。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services import review_service  # noqa: E402

DEFAULT_CASES_PATH = PROJECT_ROOT / "scripts" / "golden_eval_cases.json"


class GoldenEvalError(ValueError):
    pass


def load_golden_cases(path: Path | str | None = None) -> dict[str, Any]:
    target = Path(path) if path else DEFAULT_CASES_PATH
    if not target.exists():
        raise GoldenEvalError(f"黄金评估集文件不存在：{target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise GoldenEvalError(f"黄金评估集不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise GoldenEvalError("黄金评估集顶层必须是对象")
    return data


def evaluate_review_case(case: dict[str, Any]) -> dict[str, Any]:
    raw_issues = case.get("raw_issues") or []
    normalized = review_service.normalize_review(
        {
            "score": case.get("score", 55 if not case.get("passed") else 88),
            "passed": bool(case.get("passed")),
            "issues": raw_issues,
        }
    )
    issues = normalized.get("issues") or []
    blocking = review_service.count_blocking_issues(issues)
    expected = case.get("expected") or {}
    checks: list[dict[str, Any]] = []
    actual = {
        "normalized_count": len(issues),
        "blocking_count": blocking,
        "duplicate_removed": len([item for item in raw_issues if isinstance(item, dict)]) - len(issues),
    }
    for key, value in actual.items():
        expected_value = expected.get(key)
        if expected_value is None:
            continue
        checks.append(
            {
                "field": key,
                "expected": expected_value,
                "actual": value,
                "passed": value == expected_value,
            }
        )
    expected_categories = expected.get("categories")
    if expected_categories:
        categories = sorted({str(item.get("category")) for item in issues})
        checks.append(
            {
                "field": "categories",
                "expected": expected_categories,
                "actual": categories,
                "passed": categories == sorted(expected_categories),
            }
        )
    return {
        "id": case.get("id") or "review_case",
        "title": case.get("title") or "",
        "kind": "review",
        "passed": all(item["passed"] for item in checks) if checks else False,
        "checks": checks,
    }


def simulate_convergence(
    rounds: list[dict[str, Any]], max_fix_rounds: int
) -> dict[str, Any]:
    """模拟自动修复收敛状态机（与 auto_fix_service 的阈值保持一致）。

    每轮输入：issues（模型审稿原始问题）、passed、content_unchanged。
    规则：
    - 无问题 / passed -> passed 或 no_actionable_issues；
    - 无 blocker/major -> fix_policy_skip；
    - 同一 blocker/major 指纹连续 3 轮 -> stalled_issue（已至少修过 2 轮且未达最大轮数）；
    - 达到 max_fix_rounds -> max_fix_rounds_reached；
    - 修复稿与正文一致 -> no_content_change。
    """
    max_fix_rounds = max(1, int(max_fix_rounds or 1))
    persistent_counts: dict[str, int] = {}
    fix_count = 0
    last_issues: list[dict[str, Any]] = []
    stalled_fingerprints: list[str] = []

    for index, round_data in enumerate(rounds):
        round_no = index + 1
        normalized = review_service.normalize_review(
            {
                "score": round_data.get("score", 60),
                "passed": bool(round_data.get("passed")),
                "issues": round_data.get("issues") or [],
            }
        )
        issues = normalized.get("issues") or []
        last_issues = issues
        blocking_issues = [
            item
            for item in issues
            if str(item.get("severity") or "minor").lower() in {"blocker", "major"}
        ]
        blocking_fps = [
            review_service.issue_fingerprint(item) for item in blocking_issues
        ]
        persistent_counts = {
            fp: persistent_counts.get(fp, 0) + 1 for fp in blocking_fps
        }
        stalled_fingerprints = sorted(
            fp for fp, count in persistent_counts.items() if count >= 3
        )
        needs_attention = bool(blocking_issues)

        if normalized.get("passed") or not issues:
            return {
                "reason": "passed" if normalized.get("passed") else "no_actionable_issues",
                "round_no": round_no,
                "fix_count": fix_count,
                "needs_attention": needs_attention,
                "unresolved_blocking_count": len(blocking_issues),
                "stalled": bool(stalled_fingerprints),
            }
        if not blocking_issues:
            return {
                "reason": "fix_policy_skip",
                "round_no": round_no,
                "fix_count": fix_count,
                "needs_attention": False,
                "unresolved_blocking_count": 0,
                "stalled": bool(stalled_fingerprints),
            }
        if fix_count >= max_fix_rounds:
            return {
                "reason": "max_fix_rounds_reached",
                "round_no": round_no,
                "fix_count": fix_count,
                "needs_attention": needs_attention,
                "unresolved_blocking_count": len(blocking_issues),
                "stalled": bool(stalled_fingerprints),
            }
        if (
            fix_count >= 2
            and fix_count < max_fix_rounds
            and stalled_fingerprints
        ):
            return {
                "reason": "stalled_issue",
                "round_no": round_no,
                "fix_count": fix_count,
                "needs_attention": needs_attention,
                "unresolved_blocking_count": len(blocking_issues),
                "stalled": True,
            }
        if round_data.get("content_unchanged"):
            return {
                "reason": "no_content_change",
                "round_no": round_no,
                "fix_count": fix_count,
                "needs_attention": needs_attention,
                "unresolved_blocking_count": len(blocking_issues),
                "stalled": bool(stalled_fingerprints),
            }
        fix_count += 1

    return {
        "reason": "max_fix_rounds_reached",
        "round_no": len(rounds),
        "fix_count": fix_count,
        "needs_attention": bool(last_issues),
        "unresolved_blocking_count": review_service.count_blocking_issues(last_issues),
        "stalled": bool(stalled_fingerprints),
    }


def evaluate_convergence_case(case: dict[str, Any]) -> dict[str, Any]:
    result = simulate_convergence(
        case.get("rounds") or [], int(case.get("max_fix_rounds") or 1)
    )
    expected = case.get("expected") or {}
    checks: list[dict[str, Any]] = []
    for key, expected_value in expected.items():
        actual_value = result.get(key)
        checks.append(
            {
                "field": key,
                "expected": expected_value,
                "actual": actual_value,
                "passed": actual_value == expected_value,
            }
        )
    return {
        "id": case.get("id") or "convergence_case",
        "title": case.get("title") or "",
        "kind": "convergence",
        "passed": all(item["passed"] for item in checks) if checks else False,
        "checks": checks,
        "result": result,
    }


def run_golden_eval(path: Path | str | None = None) -> dict[str, Any]:
    data = load_golden_cases(path)
    results = [
        evaluate_review_case(case) for case in data.get("review_cases") or []
    ] + [
        evaluate_convergence_case(case)
        for case in data.get("convergence_cases") or []
    ]
    total = len(results)
    passed = sum(1 for item in results if item["passed"])
    failed = [
        {
            "id": item["id"],
            "checks": [check for check in item["checks"] if not check["passed"]],
        }
        for item in results
        if not item["passed"]
    ]
    return {
        "version": data.get("version", 1),
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total * 100, 1) if total else 0.0,
        "ok": total > 0 and passed == total,
        "results": results,
        "failures": failed,
    }


def format_report(summary: dict[str, Any]) -> str:
    lines = [
        "豆包写作 · 黄金评估集报告",
        f"通过 {summary['passed']}/{summary['total']}（{summary['pass_rate']}%）",
        "",
    ]
    for item in summary.get("results") or []:
        mark = "PASS" if item["passed"] else "FAIL"
        lines.append(f"[{mark}] {item['id']} · {item['title']}")
        for check in item.get("checks") or []:
            if not check["passed"]:
                lines.append(
                    f"    - {check['field']}: 期望 {check['expected']!r}，实际 {check['actual']!r}"
                )
    if summary.get("ok"):
        lines.append("")
        lines.append("全部黄金用例通过。")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    as_json = "--json" in args
    cases_path = None
    if "--cases" in args:
        index = args.index("--cases")
        if index + 1 < len(args):
            cases_path = args[index + 1]
    try:
        summary = run_golden_eval(cases_path)
    except GoldenEvalError as exc:
        print(f"黄金评估集错误：{exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2) if as_json else format_report(summary))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())