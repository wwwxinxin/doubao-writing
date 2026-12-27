"""豆包写作本地发布校验脚本。

特点：
- 默认 dry-run：只检查、打印计划，不写任何文件；
- --apply 才会执行：时间戳备份旧产物 + 写入 SHA256 清单；
- --verify-manifest 可按已有清单复核目录是否被修改；
- 只处理本地文件，不联网、不读取或上传任何密钥。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGET = PROJECT_ROOT / "dist" / "DoubaoWriting"
DEFAULT_BACKUP_ROOT = PROJECT_ROOT / "backups" / "releases"
DEFAULT_MANIFEST_ROOT = PROJECT_ROOT / "releases"

REQUIRED_SOURCE_FILES = [
    "run_desktop.py",
    "app/main.py",
    "frontend/index.html",
    "frontend/app.js",
    "frontend/styles.css",
    ".env.example",
    "scripts/build_windows.ps1",
]

FORBIDDEN_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".pem", ".pfx"}
FORBIDDEN_NAMES = {".env", "id_rsa", "id_ed25519"}
FORBIDDEN_KEYWORDS = ("墨蜂", "mofeng")
IGNORED_DIR_NAMES = {"__pycache__", ".pytest_cache", "node_modules"}


@dataclass
class CheckResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)

    def ok(self, message: str) -> None:
        self.checks.append(f"[OK] {message}")

    def warn(self, message: str) -> None:
        self.warnings.append(message)
        self.checks.append(f"[WARN] {message}")

    def fail(self, message: str) -> None:
        self.errors.append(message)
        self.checks.append(f"[FAIL] {message}")

    @property
    def passed(self) -> bool:
        return not self.errors


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_files(target: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(target.rglob("*")):
        if not path.is_file():
            continue
        if any(part in IGNORED_DIR_NAMES for part in path.relative_to(target).parts):
            continue
        files.append(path)
    return files


def check_source(root: Path, result: CheckResult) -> None:
    for rel in REQUIRED_SOURCE_FILES:
        path = root / rel
        if path.is_file():
            result.ok(f"源文件存在：{rel}")
        else:
            result.fail(f"缺少源文件：{rel}")
    if (root / ".env").exists():
        result.warn("仓库根目录存在 .env（仅本机使用，不应进入发布包或提交）")
    for zip_path in root.glob("*.zip"):
        result.warn(f"仓库根目录发现 zip 文件，请确认未打进发布包：{zip_path.name}")


def check_target(target: Path, result: CheckResult, *, require_exe: bool = True) -> list[Path]:
    if not target.exists() or not target.is_dir():
        result.fail(f"发布目录不存在：{target}")
        return []
    result.ok(f"发布目录存在：{target}")

    exe = target / "DoubaoWriting.exe"
    if exe.is_file():
        result.ok("存在 DoubaoWriting.exe")
    elif require_exe:
        result.fail("缺少 DoubaoWriting.exe")
    else:
        result.warn("未找到 DoubaoWriting.exe（非打包目录可忽略）")

    files = collect_files(target)
    if not files:
        result.fail("发布目录为空")
        return files

    total_bytes = sum(path.stat().st_size for path in files)
    result.ok(f"待发布文件 {len(files)} 个，共 {total_bytes / (1024 * 1024):.2f} MB")

    frontend_index = target / "frontend" / "index.html"
    if frontend_index.is_file():
        result.ok("前端入口 frontend/index.html 已包含")
    elif (target / "_internal" / "frontend" / "index.html").is_file():
        result.ok("前端入口 _internal/frontend/index.html 已包含")
    else:
        result.warn("未在发布目录中发现 frontend/index.html，请确认 PyInstaller 已打包前端资源")

    for path in files:
        rel = path.relative_to(target).as_posix()
        lower_name = path.name.lower()
        is_env_file = lower_name == ".env" or (
            lower_name.startswith(".env.") and lower_name != ".env.example"
        )
        if is_env_file or lower_name in FORBIDDEN_NAMES:
            result.fail(f"发布包含敏感文件：{rel}")
        is_certifi_bundle = "certifi/" in rel.lower() or lower_name == "cacert.pem"
        if path.suffix.lower() in FORBIDDEN_SUFFIXES and not is_certifi_bundle:
            result.fail(f"发布包含数据库或证书类文件：{rel}")
        if any(keyword.lower() in rel.lower() for keyword in FORBIDDEN_KEYWORDS):
            result.fail(f"发布包含不应分发的第三方源码关键词：{rel}")
        if any(part in IGNORED_DIR_NAMES for part in path.relative_to(target).parts):
            result.warn(f"发布包含缓存目录：{rel}")
            break
    return files


def build_manifest(target: Path, files: list[Path], manifest_root: Path, applied: bool, result: CheckResult) -> dict:
    entries = []
    total_bytes = 0
    for path in files:
        size = path.stat().st_size
        total_bytes += size
        entries.append(
            {
                "path": path.relative_to(target).as_posix(),
                "size": size,
                "sha256": sha256_file(path),
            }
        )
    return {
        "app": "豆包写作",
        "target": str(target),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "applied": applied,
        "manifest_root": str(manifest_root),
        "file_count": len(entries),
        "total_bytes": total_bytes,
        "files": entries,
    }


def backup_target(target: Path, backup_root: Path, timestamp: str) -> Path | None:
    if not target.exists() or not target.is_dir():
        return None
    backup_root.mkdir(parents=True, exist_ok=True)
    backup_zip = backup_root / f"{target.name}_{timestamp}.zip"
    with zipfile.ZipFile(backup_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in collect_files(target):
            archive.write(path, arcname=f"{target.name}/{path.relative_to(target).as_posix()}")
    return backup_zip


def write_manifest(manifest: dict, manifest_root: Path, timestamp: str, target: Path) -> tuple[Path, Path]:
    manifest_root.mkdir(parents=True, exist_ok=True)
    json_path = manifest_root / f"{target.name}_{timestamp}.sha256.json"
    text_path = manifest_root / f"{target.name}_{timestamp}.sha256.txt"
    json_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [f"{entry['sha256']}  {entry['path']}" for entry in manifest["files"]]
    text_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, text_path


def verify_manifest(manifest_path: Path, target_override: Path | None, result: CheckResult) -> None:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        result.fail(f"无法读取清单 {manifest_path}：{exc}")
        return
    target = target_override or Path(manifest.get("target") or DEFAULT_TARGET)
    if not target.is_dir():
        result.fail(f"校验目录不存在：{target}")
        return
    raw_files = manifest.get("files", [])
    if not isinstance(raw_files, list):
        result.fail("清单格式无效：files 不是数组")
        return
    expected: dict[str, dict] = {}
    for entry in raw_files:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("path"), str)
            or not entry.get("path")
            or not isinstance(entry.get("sha256"), str)
        ):
            result.fail("清单格式无效：存在缺少 path 或 sha256 的条目")
            return
        expected[entry["path"]] = entry
    actual_files = collect_files(target)
    actual_paths = {path.relative_to(target).as_posix() for path in actual_files}
    missing = sorted(set(expected) - actual_paths)
    extra = sorted(actual_paths - set(expected))
    if missing:
        result.fail(f"清单缺少文件（{len(missing)}）：{', '.join(missing[:5])}")
    if extra:
        result.fail(f"目录多出文件（{len(extra)}）：{', '.join(extra[:5])}")
    changed = []
    for path in actual_files:
        rel = path.relative_to(target).as_posix()
        entry = expected.get(rel)
        if not entry:
            continue
        if path.stat().st_size != entry.get("size") or sha256_file(path) != entry.get("sha256"):
            changed.append(rel)
    if changed:
        result.fail(f"SHA256 不一致文件（{len(changed)}）：{', '.join(changed[:5])}")
    if not missing and not extra and not changed:
        result.ok(f"清单校验通过：{len(expected)} 个文件 SHA256 全部一致")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="豆包写作发布校验（默认 dry-run）")
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT, help="项目根目录")
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET, help="待发布目录，默认 dist/DoubaoWriting")
    parser.add_argument("--apply", action="store_true", help="执行时间戳备份并写入 SHA256 清单；不加即 dry-run")
    parser.add_argument("--skip-backup", action="store_true", help="apply 时跳过备份")
    parser.add_argument("--allow-missing-exe", action="store_true", help="不要求 DoubaoWriting.exe（用于低版本测试）")
    parser.add_argument("--backup-root", type=Path, default=DEFAULT_BACKUP_ROOT)
    parser.add_argument("--manifest-root", type=Path, default=DEFAULT_MANIFEST_ROOT)
    parser.add_argument("--verify-manifest", type=Path, default=None, help="按已有 SHA256 清单复核目录")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    root = args.root.resolve()
    target = args.target.resolve()
    result = CheckResult()

    if args.verify_manifest:
        verify_manifest(args.verify_manifest.resolve(), target if target.exists() else None, result)
        print("\n".join(result.checks))
        print(f"结果：{'通过' if result.passed else '未通过'}")
        return 0 if result.passed else 1

    check_source(root, result)
    files = check_target(target, result, require_exe=not args.allow_missing_exe)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    manifest = build_manifest(target, files, args.manifest_root.resolve(), args.apply, result)
    sha_preview = {entry["path"]: entry["sha256"][:12] for entry in manifest["files"][:5]}

    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"== 豆包写作发布校验 [{mode}] ==")
    print("\n".join(result.checks))
    print(f"清单摘要：{manifest['file_count']} 个文件 / {manifest['total_bytes']} 字节")
    if sha_preview:
        print("SHA256 预览（前 5 个）：")
        for rel, digest in sha_preview.items():
            print(f"  {digest}…  {rel}")

    if not args.apply:
        print("\n[dry-run] 未写入任何文件。")
        print(f"将执行：1) 备份 {target.name} 到 {args.backup_root} （如目录存在且未 --skip-backup）")
        print(f"        2) 写入 SHA256 清单到 {args.manifest_root}\\{target.name}_{timestamp}.sha256.json/.txt")
        print("结果：通过（dry-run）" if result.passed else "结果：存在阻断项，apply 已中止")
        return 0 if result.passed else 1

    if not result.passed:
        print("\n校验存在阻断项，未执行备份或写清单。")
        return 1

    backup_zip = None
    if not args.skip_backup:
        backup_zip = backup_target(target, args.backup_root.resolve(), timestamp)
        if backup_zip:
            print(f"已备份旧产物：{backup_zip}（{backup_zip.stat().st_size / (1024 * 1024):.2f} MB）")
    json_path, text_path = write_manifest(manifest, args.manifest_root.resolve(), timestamp, target)
    print(f"已写入 SHA256 清单：{json_path}")
    print(f"已写入 SHA256 文本：{text_path}")
    print("结果：通过（apply 完成）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())