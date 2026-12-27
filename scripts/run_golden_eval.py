"""黄金评估集命令行入口。

用法：
    python scripts/run_golden_eval.py              # 人类可读报告
    python scripts/run_golden_eval.py --json       # JSON 输出（CI / 脚本调用）
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services import golden_eval_service  # noqa: E402


def main() -> int:
    return golden_eval_service.main()


if __name__ == "__main__":
    raise SystemExit(main())