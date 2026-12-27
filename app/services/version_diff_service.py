from __future__ import annotations

from difflib import SequenceMatcher


def _normalize(text: str | None) -> str:
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


def _split_lines(text: str) -> list[str]:
    normalized = _normalize(text).rstrip("\n")
    if not normalized:
        return []
    return normalized.split("\n")


def _append_segment(segments: list[dict[str, str]], op: str, text: str) -> None:
    if not text:
        return
    if segments and segments[-1]["op"] == op:
        segments[-1]["text"] += text
    else:
        segments.append({"op": op, "text": text})


def _inline_diff(old_line: str, new_line: str) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """对同一段落内的改动做字符级对比，保留相同片段方便定位。"""
    matcher = SequenceMatcher(None, old_line, new_line, autojunk=False)
    old_segments: list[dict[str, str]] = []
    new_segments: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        old_chunk = old_line[i1:i2]
        new_chunk = new_line[j1:j2]
        if tag == "equal":
            _append_segment(old_segments, "equal", old_chunk)
            _append_segment(new_segments, "equal", new_chunk)
        elif tag == "delete":
            _append_segment(old_segments, "delete", old_chunk)
        elif tag == "insert":
            _append_segment(new_segments, "insert", new_chunk)
        else:
            _append_segment(old_segments, "delete", old_chunk)
            _append_segment(new_segments, "insert", new_chunk)
    return old_segments, new_segments


def _lines_chars(lines: list[str]) -> int:
    return sum(len(line) for line in lines)


def compare_texts(left_content: str | None, right_content: str | None) -> dict:
    """逐段对比两版正文，返回统计数据和可用于前端高亮渲染的差异块。"""
    left_lines = _split_lines(left_content or "")
    right_lines = _split_lines(right_content or "")

    matcher = SequenceMatcher(None, left_lines, right_lines, autojunk=False)
    blocks: list[dict] = []
    common_chars = 0
    added_chars = 0
    removed_chars = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            lines = left_lines[i1:i2]
            blocks.append({"type": "equal", "lines": lines})
            common_chars += _lines_chars(lines)
        elif tag == "delete":
            lines = left_lines[i1:i2]
            blocks.append({"type": "delete", "lines": lines})
            removed_chars += _lines_chars(lines)
        elif tag == "insert":
            lines = right_lines[j1:j2]
            blocks.append({"type": "insert", "lines": lines})
            added_chars += _lines_chars(lines)
        else:
            old_lines = left_lines[i1:i2]
            new_lines = right_lines[j1:j2]
            paired = min(len(old_lines), len(new_lines))
            for index in range(paired):
                old_segments, new_segments = _inline_diff(old_lines[index], new_lines[index])
                blocks.append(
                    {
                        "type": "replace",
                        "old_segments": old_segments,
                        "new_segments": new_segments,
                    }
                )
                common_chars += sum(
                    len(segment["text"]) for segment in old_segments if segment["op"] == "equal"
                )
                removed_chars += sum(
                    len(segment["text"]) for segment in old_segments if segment["op"] == "delete"
                )
                added_chars += sum(
                    len(segment["text"]) for segment in new_segments if segment["op"] == "insert"
                )
            if len(old_lines) > paired:
                extra_old = old_lines[paired:]
                blocks.append({"type": "delete", "lines": extra_old})
                removed_chars += _lines_chars(extra_old)
            elif len(new_lines) > paired:
                extra_new = new_lines[paired:]
                blocks.append({"type": "insert", "lines": extra_new})
                added_chars += _lines_chars(extra_new)

    changed_blocks = sum(1 for block in blocks if block["type"] != "equal")
    left_chars = common_chars + removed_chars
    right_chars = common_chars + added_chars
    if left_chars == 0 and right_chars == 0:
        similarity = 100.0
    elif left_chars == 0 or right_chars == 0:
        similarity = 0.0
    else:
        similarity = round((200.0 * common_chars) / (left_chars + right_chars), 1)

    return {
        "stats": {
            "left_chars": left_chars,
            "right_chars": right_chars,
            "added_chars": added_chars,
            "removed_chars": removed_chars,
            "unchanged_chars": common_chars,
            "similarity": similarity,
            "has_changes": changed_blocks > 0,
            "changed_blocks": changed_blocks,
        },
        "blocks": blocks,
    }