from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services import golden_eval_service  # noqa: E402


def main() -> None:
    summary = golden_eval_service.run_golden_eval()
    assert summary["total"] >= 10, summary
    assert summary["ok"], summary["failures"]
    cases = golden_eval_service.load_golden_cases()
    ids = {item["id"] for item in cases["review_cases"]} | {
        item["id"] for item in cases["convergence_cases"]
    }
    assert len(ids) == summary["total"], "黄金用例 id 不应重复"
    print("GOLDEN_EVAL_FLOW_OK", summary["passed"], "/", summary["total"])


if __name__ == "__main__":
    main()