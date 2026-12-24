"""Command line interface for coldcheck."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, TextIO

from . import __version__
from .config import ConfigError, RuleConfig
from .engine import ADVISORY_TEXT, Draft, DraftError, Report, check_draft


class InputError(Exception):
    """User-facing input problem; maps to exit code 2."""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="coldcheck",
        description=(
            "冷邮件草稿投递前确定性文案体检：检查长度、合并标签、措辞、全大写、"
            "感叹号、链接、CTA 与问句数量。不预测送达率，不构成法律意见。"
        ),
    )
    parser.add_argument(
        "draft",
        nargs="?",
        help="JSON 草稿文件路径；用 - 表示从标准输入读取 JSON",
    )
    parser.add_argument("--subject", help="邮件主题（需与 --body-file 搭配使用）")
    parser.add_argument(
        "--body-file",
        help="正文的 UTF-8 纯文本文件路径；用 - 表示从标准输入读取正文",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="输出机器可读的 JSON（含 score/grade/findings）",
    )
    parser.add_argument(
        "--rules",
        help="规则覆盖文件（JSON 对象）：可调整任意阈值或替换词表，详见 README",
    )
    parser.add_argument(
        "--compliance",
        action="store_true",
        help="额外检查发件人身份、退订提示、实体地址（信息级提醒，非法律意见）",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"coldcheck {__version__}",
    )
    return parser


def _read_bytes(path: str, stdin: TextIO) -> bytes:
    if path == "-":
        buffer = getattr(stdin, "buffer", None)
        if buffer is not None:
            return buffer.read()
        data = stdin.read()
        return data.encode("utf-8") if isinstance(data, str) else bytes(data)
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        raise InputError(f"找不到文件：{path}") from None
    except IsADirectoryError:
        raise InputError(f"需要文件而不是目录：{path}") from None
    except PermissionError:
        raise InputError(f"没有权限读取文件：{path}") from None
    except OSError as exc:
        raise InputError(f"无法读取文件 {path}：{exc}") from None


def _decode_utf8(data: bytes, label: str) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InputError(f"{label} 不是有效的 UTF-8 文本") from None


def _load_json_object(path: str, stdin: TextIO, label: str) -> dict[str, Any]:
    text = _decode_utf8(_read_bytes(path, stdin), label)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(
            f"{label} 不是有效 JSON：第 {exc.lineno} 行第 {exc.colno} 列，{exc.msg}"
        ) from None
    if not isinstance(data, dict):
        raise InputError(f"{label} 的顶层必须是 JSON 对象")
    return data


def _draft_from_json(data: Mapping[str, Any]) -> Draft:
    allowed = ("subject", "body", "to", "placeholders", "sender", "check_compliance")
    unknown = [key for key in data if key not in allowed]
    if unknown:
        raise InputError("草稿含未知字段: " + ", ".join(sorted(map(str, unknown))))
    for required in ("subject", "body"):
        if required not in data:
            raise InputError(f"草稿缺少必填字段 {required}")
        if not isinstance(data[required], str):
            raise InputError(f"草稿字段 {required} 必须是字符串")
    compliance = data.get("check_compliance", False)
    if not isinstance(compliance, bool):
        raise InputError("草稿字段 check_compliance 必须是布尔值")
    try:
        draft = Draft(
            subject=data["subject"],
            body=data["body"],
            to=data.get("to"),
            placeholders=data.get("placeholders"),
            sender=data.get("sender"),
            check_compliance=compliance,
        )
    except DraftError as exc:
        raise InputError(str(exc)) from None
    return draft


def _load_rules(path: str | None, stdin: TextIO) -> RuleConfig:
    if path is None:
        return RuleConfig()
    data = _load_json_object(path, stdin, "规则文件")
    try:
        return RuleConfig.from_mapping(data)
    except ConfigError as exc:
        raise InputError(str(exc)) from None


def _format_human(report: Report) -> str:
    counts = report.counts
    if report.exit_code:
        verdict = "结论：需修改（存在 high/medium 发现）｜退出码 1"
    else:
        verdict = "结论：通过（无 high/medium 发现）｜退出码 0"
    metrics = report.metrics
    lines = [
        "coldcheck · 冷邮件草稿投递前文案体检",
        f"{verdict}｜评分 {report.score}/100｜等级 {report.grade}",
        (
            f"规模：主题 {metrics['subject_chars']} 字符；正文 {metrics['body_words']} 词 / "
            f"{metrics['body_paragraphs']} 段 / {metrics['body_sentences']} 句；"
            f"链接 {metrics['links']}（裸链接 {metrics['bare_links']}）"
        ),
        (
            f"发现：high {counts['high']} · medium {counts['medium']} · "
            f"low {counts['low']} · info {counts['info']}"
        ),
    ]
    if not report.findings:
        lines.append("未发现问题。")
    for finding in report.findings:
        lines.append("")
        lines.append(f"[{finding.severity}] {finding.rule}")
        lines.append(f"  位置：{finding.location}")
        lines.append(f"  问题：{finding.message}")
        if finding.evidence:
            lines.append(f"  证据：{finding.evidence}")
        lines.append(f"  建议：{finding.advice}")
    lines.append("")
    lines.append("说明：" + ADVISORY_TEXT)
    return "\n".join(lines)


def _write_text(stream: TextIO, text: str) -> None:
    try:
        stream.write(text)
    except UnicodeEncodeError:
        # Last-resort fallback for unusual console encodings in tests/embedders.
        encoding = getattr(stream, "encoding", None) or "utf-8"
        stream.write(text.encode(encoding, errors="replace").decode(encoding))


def main(
    argv: list[str] | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr
    for stream in (stdout, stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass

    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.draft is not None:
            if args.subject is not None or args.body_file is not None:
                raise InputError("JSON 草稿模式不能同时使用 --subject 或 --body-file")
            data = _load_json_object(args.draft, stdin, "草稿 JSON")
            draft = _draft_from_json(data)
        else:
            if args.subject is None or args.body_file is None:
                raise InputError(
                    "请提供 JSON 草稿路径，或同时提供 --subject 与 --body-file（正文可用 - 从标准输入读取）"
                )
            body_raw = _decode_utf8(_read_bytes(args.body_file, stdin), "正文")
            try:
                draft = Draft(subject=args.subject, body=body_raw)
            except DraftError as exc:
                raise InputError(str(exc)) from None
        config = _load_rules(args.rules, stdin)
        if args.compliance and not draft.check_compliance:
            draft = Draft(
                subject=draft.subject,
                body=draft.body,
                to=draft.to,
                placeholders=draft.placeholders,
                sender=draft.sender,
                check_compliance=True,
            )
        try:
            report = check_draft(draft, config)
        except DraftError as exc:
            raise InputError(str(exc)) from None
    except InputError as exc:
        _write_text(stderr, f"coldcheck: 输入错误：{exc}\n")
        return 2

    if args.json_output:
        payload: dict[str, Any] = {"tool": "coldcheck", "version": __version__}
        payload.update(report.to_dict())
        payload["advisory"] = ADVISORY_TEXT
        output = json.dumps(payload, ensure_ascii=False, indent=2)
    else:
        output = _format_human(report)
    _write_text(stdout, output + "\n")
    return report.exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
