"""Deterministic pre-send copy hygiene checks for cold-email drafts.

This module is deliberately dependency-free and deterministic: the same draft
and config always produce the same findings, score and exit code.  It checks
copy only.  It does not authenticate, send, predict inbox placement or give
legal advice.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from .config import RuleConfig


class DraftError(ValueError):
    """Raised when a draft object does not match the input schema."""


SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
DEDUCTIONS = {"high": 30, "medium": 15, "low": 5, "info": 0}
GRADE_BANDS: tuple[tuple[int, str], ...] = ((90, "A"), (75, "B"), (60, "C"), (0, "D"))

ADVISORY_TEXT = (
    "评分只反映本工具确定性启发式规则的命中情况，是文案卫生分，"
    "不预测送达率、不保证进入收件箱、不构成法律意见。"
)

_SEVERITIES = ("high", "medium", "low", "info")
_SENDER_KEYS = ("name", "email", "address", "unsubscribe_url")
_DRAFT_KEYS = ("subject", "body", "to", "placeholders", "sender", "check_compliance")

_DOUBLE_BRACE_RE = re.compile(r"\{\{[^{}\n]{0,80}\}\}")

# Link syntaxes, in priority order.  A markdown/HTML/autolink span is reserved
# first; raw URLs are only searched in the remaining gaps.
_MD_LINK_RE = re.compile(r"(!?)\[([^\]\n]+)\]\(((?:https?://|www\.)[^\s)]+)\)", re.I)
_HTML_A_RE = re.compile(
    r"<a\b[^>]*\bhref\s*=\s*([\"'])(https?://[^\"']+)\1[^>]*>(.*?)</a\s*>",
    re.I | re.S,
)
_AUTOLINK_RE = re.compile(r"<(https?://[^\s<>]+)>", re.I)
_RAW_URL_RE = re.compile(r"(?i)(?<![A-Za-z0-9@._-])(?:https?://|www\.)[^\s<>\"'`]+")
_TAG_RE = re.compile(r"<[^>]+>")
_TOKEN_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
_CJK_RE = re.compile(
    r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]"
)
_LATIN_TOKEN_RE = re.compile(
    r"[A-Za-z0-9\u00c0-\u024f]+(?:['’\-][A-Za-z0-9\u00c0-\u024f]+)*"
)
_SENTENCE_CHUNK_RE = re.compile(r"[^\n.!?。！？]+")
_EXCL_RUN_RE = re.compile(r"[!！]{2,}")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_POSTAL_EN_RE = re.compile(
    r"\b\d{1,6}\s+(?:[A-Za-z0-9.\-]+\s+){0,4}"
    r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|Lane|Ln\.?|Drive|Dr\.?)\b",
    re.I,
)
_POSTAL_ZH_RE = re.compile(r"[\u4e00-\u9fff]{2,}(?:路|街|大道|弄)[0-9０-９]+号")
_OPT_OUT_CUES = (
    "unsubscribe",
    "opt out",
    "opt-out",
    "optout",
    "stop receiving",
    "no longer receive",
    "退订",
    "取消订阅",
    "不再接收",
    "停止接收",
)

_CTA_LABELS = {
    "call": "预约通话/演示",
    "reply": "回复邮件",
    "click": "点击链接",
    "signup": "注册/报名",
    "download": "下载资料",
    "purchase": "购买/领取",
    "start": "开始试用",
}


@dataclass(frozen=True)
class Draft:
    """One cold-email draft.

    ``placeholders`` is either a mapping ``{token: value}`` whose entries are
    substituted literally before checks, or a list of extra literal tokens
    that should be reported as unresolved merge tags.
    """

    subject: str
    body: str
    to: str | list[str] | tuple[str, ...] | None = None
    placeholders: Mapping[str, str] | list[str] | tuple[str, ...] | None = None
    sender: Mapping[str, str] | None = None
    check_compliance: bool = False


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    category: str
    location: str
    message: str
    advice: str
    evidence: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "category": self.category,
            "location": self.location,
            "message": self.message,
            "advice": self.advice,
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class Report:
    score: int
    grade: str
    findings: tuple[Finding, ...]
    counts: Mapping[str, int]
    metrics: Mapping[str, Any]

    @property
    def exit_code(self) -> int:
        return 1 if (self.counts.get("high", 0) or self.counts.get("medium", 0)) else 0

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "grade": self.grade,
            "ok": self.ok,
            "exit_code": self.exit_code,
            "counts": dict(self.counts),
            "metrics": dict(self.metrics),
            "findings": [finding.to_dict() for finding in self.findings],
        }


@dataclass(frozen=True)
class _Link:
    start: int
    end: int
    url: str
    kind: str  # md | html | auto | raw
    bare: bool
    text: str | None = None
    text_span: tuple[int, int] | None = None


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate_draft(draft: Draft) -> None:
    if not isinstance(draft, Draft):
        raise DraftError("草稿必须是 coldcheck.Draft")
    if not isinstance(draft.subject, str):
        raise DraftError("subject 必须是字符串")
    if not isinstance(draft.body, str):
        raise DraftError("body 必须是字符串")
    if draft.to is not None:
        if isinstance(draft.to, str):
            pass
        elif isinstance(draft.to, (list, tuple)) and all(
            isinstance(item, str) for item in draft.to
        ):
            pass
        else:
            raise DraftError("to 必须是字符串或字符串列表")
    if draft.placeholders is not None:
        if isinstance(draft.placeholders, Mapping):
            for key, value in draft.placeholders.items():
                if not isinstance(key, str) or not key:
                    raise DraftError("placeholders 的键必须是非空字符串")
                if not isinstance(value, str):
                    raise DraftError("placeholders 的值必须是字符串")
        elif isinstance(draft.placeholders, (list, tuple)):
            if any(
                not isinstance(item, str) or not item for item in draft.placeholders
            ):
                raise DraftError("placeholders 列表只能包含非空字符串")
        else:
            raise DraftError("placeholders 必须是对象或字符串列表")
    if draft.sender is not None:
        if not isinstance(draft.sender, Mapping):
            raise DraftError("sender 必须是对象")
        unknown = [key for key in draft.sender if key not in _SENDER_KEYS]
        if unknown:
            raise DraftError(
                "sender 含未知字段: " + ", ".join(sorted(map(str, unknown)))
            )
        for key, value in draft.sender.items():
            if not isinstance(value, str):
                raise DraftError(f"sender.{key} 必须是字符串")
    if not isinstance(draft.check_compliance, bool):
        raise DraftError("check_compliance 必须是布尔值")


# ---------------------------------------------------------------------------
# Text preparation and small helpers
# ---------------------------------------------------------------------------


def _line_col(text: str, pos: int) -> tuple[int, int]:
    pos = max(0, min(pos, len(text)))
    line = text.count("\n", 0, pos) + 1
    last = text.rfind("\n", 0, pos)
    col = pos - last
    return line, col


def _loc(region: str, text: str, pos: int | None = None) -> str:
    if pos is None:
        return region
    line, col = _line_col(text, pos)
    return f"{region}@{line}:{col}"


def _truncate(text: str, limit: int = 80) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def _trim_url(url: str) -> str:
    closing = {")": "(", "]": "[", "}": "{"}
    while url:
        last = url[-1]
        if last in ".,;:!?，。；：！？、":
            url = url[:-1]
        elif last in closing and url.count(last) > url.count(closing[last]):
            url = url[:-1]
        else:
            break
    return url


def _blank(chars: list[str], text: str, start: int, end: int) -> None:
    for index in range(start, end):
        chars[index] = "\n" if text[index] == "\n" else " "


def _overlay(chars: list[str], start: int, end: int, replacement: str) -> None:
    """Write replacement at [start, end), padded with spaces; never grow."""
    available = end - start
    for offset, char in enumerate(replacement[:available]):
        chars[start + offset] = char


def _prepare_text(text: str) -> tuple[list[_Link], str]:
    """Find links and build a same-length scan copy with URLs masked.

    The scan copy keeps inline anchor text, replaces raw/auto URLs with the
    single token ``link`` padded with spaces, and blanks Markdown/HTML markup.
    Because it has exactly the same length as ``text``, every match position
    maps back to the original draft for line/column and evidence.
    """
    links: list[_Link] = []
    reserved: list[tuple[int, int]] = []

    for match in _HTML_A_RE.finditer(text):
        inner = match.group(3)
        start, end = match.start(), match.end()
        inner_clean = _TAG_RE.sub(lambda m: " " * len(m.group(0)), inner)
        links.append(
            _Link(
                start,
                end,
                match.group(2),
                "html",
                False,
                inner_clean,
                (match.start(3), match.end(3)),
            )
        )
        reserved.append((start, end))

    for match in _MD_LINK_RE.finditer(text):
        start, end = match.start(), match.end()
        if any(r_start <= start < r_end for r_start, r_end in reserved):
            continue
        links.append(
            _Link(
                start,
                end,
                match.group(3),
                "md",
                False,
                text[match.start(2) : match.end(2)],
                (match.start(2), match.end(2)),
            )
        )
        reserved.append((start, end))

    for match in _AUTOLINK_RE.finditer(text):
        start, end = match.start(), match.end()
        if any(r_start <= start < r_end for r_start, r_end in reserved):
            continue
        links.append(_Link(start, end, match.group(1), "auto", False))
        reserved.append((start, end))

    # Raw URLs are searched only in gaps not already claimed.
    base = list(text)
    for start, end in reserved:
        _blank(base, text, start, end)
    gap_text = "".join(base)
    for match in _RAW_URL_RE.finditer(gap_text):
        url = _trim_url(match.group(0))
        if not url:
            continue
        start = match.start()
        end = start + len(url)
        if any(r_start <= start < r_end for r_start, r_end in reserved):
            continue
        links.append(_Link(start, end, url, "raw", True))
        reserved.append((start, end))

    links.sort(key=lambda link: link.start)
    chars = list(text)
    for link in links:
        _blank(chars, text, link.start, link.end)
        if (
            link.kind in ("html", "md")
            and link.text is not None
            and link.text_span is not None
        ):
            # Inline anchor text stays at its original offset; surrounding
            # markup and URL characters remain blank.
            _overlay(chars, link.text_span[0], link.text_span[1], link.text)
        else:
            _overlay(chars, link.start, link.end, " link ")
    return links, "".join(chars)


def _count_tokens(text: str) -> int:
    """Hybrid token count: each CJK/kana/hangul character counts once,
    Latin/number runs count as words.  Masked URLs appear as ``link``."""
    return len(_CJK_RE.findall(text)) + len(_LATIN_TOKEN_RE.findall(text))


def _phrase_regex(phrase: str, *, case_insensitive: bool = True) -> re.Pattern[str]:
    parts = phrase.strip().split()
    escaped = r"\s+".join(re.escape(part) for part in parts)
    escaped = escaped.replace("'", "['’]").replace("’", "['’]")
    first_alnum = bool(re.match(r"[A-Za-z0-9]", phrase.strip()))
    last_alnum = bool(re.search(r"[A-Za-z0-9]$", phrase.strip()))
    prefix = r"(?<![A-Za-z0-9])" if first_alnum else ""
    suffix = r"(?![A-Za-z0-9])" if last_alnum else ""
    flags = re.I if case_insensitive else 0
    return re.compile(prefix + escaped + suffix, flags)


def _iter_matches(text: str, phrase: str) -> list[tuple[int, int]]:
    try:
        pattern = _phrase_regex(phrase)
    except re.error:
        return []
    return [(m.start(), m.end()) for m in pattern.finditer(text) if m.end() > m.start()]


def _parse_paragraphs(text: str) -> int:
    count = 0
    in_paragraph = False
    for line in text.splitlines():
        if line.strip():
            if not in_paragraph:
                count += 1
                in_paragraph = True
        else:
            in_paragraph = False
    return count


# ---------------------------------------------------------------------------
# Individual rule groups
# ---------------------------------------------------------------------------


def _merge_tag_findings(
    region: str, original: str, extra_tokens: list[str], cfg: RuleConfig
) -> list[Finding]:
    hits: dict[tuple[int, int], str] = {}
    for match in _DOUBLE_BRACE_RE.finditer(original):
        if match.end() == match.start():
            continue
        hits[(match.start(), match.end())] = match.group(0)

    labels = sorted(cfg.placeholder_labels, key=len, reverse=True)
    if labels:
        alternatives = []
        for label in labels:
            parts = label.strip().split()
            alternatives.append(r"\s+".join(re.escape(part) for part in parts))
        label_re = re.compile(r"\[\s*(?:" + "|".join(alternatives) + r")\s*\]", re.I)
        for match in label_re.finditer(original):
            start, end = match.start(), match.end()
            # "[Company](https://...)" is a Markdown link anchor, not a tag.
            if end < len(original) and original[end] in "([":
                continue
            backslashes = 0
            cursor = start - 1
            while cursor >= 0 and original[cursor] == "\\":
                backslashes += 1
                cursor -= 1
            if backslashes % 2 == 1:
                continue
            hits[(start, end)] = match.group(0)

    for token in extra_tokens:
        cursor = 0
        while True:
            found = original.find(token, cursor)
            if found < 0:
                break
            hits[(found, found + len(token))] = token
            cursor = found + max(1, len(token))

    findings: list[Finding] = []
    for (start, end), token in sorted(hits.items()):
        findings.append(
            Finding(
                rule="merge-tag",
                severity="high",
                category="template",
                location=_loc(region, original, start),
                message=f"发现疑似未替换的合并标签「{_truncate(token, 50)}」。",
                advice="发送前用真实内容替换该标签；若已手工确认它是正文的一部分，可改写措辞或调整 --rules 的 placeholder_labels。",
                evidence=_truncate(token, 60),
            )
        )
        if len(findings) >= 40:
            break
    return findings


def _subject_length_finding(subject: str, cfg: RuleConfig) -> list[Finding]:
    stripped = subject.strip()
    if not stripped:
        return []
    length = len(stripped)
    severity = None
    if length > cfg.subject_high:
        severity = "medium"
    elif length > cfg.subject_low:
        severity = "low"
    if severity is None:
        return []
    return [
        Finding(
            rule="subject-length",
            severity=severity,
            category="length",
            location="subject",
            message=(
                f"主题长 {length} 字符（按 Unicode 码点、去首尾空白计）；"
                f"阈值：超过 {cfg.subject_low} 提醒，超过 {cfg.subject_high} 需修改。"
            ),
            advice="把主题收短到一眼能读完：保留具体对象或问题，删去修饰语；移动端预览通常只露出前几十个字符。",
            evidence=_truncate(stripped, 80),
        )
    ]


def _body_shape_findings(
    scan_body: str, cfg: RuleConfig, metrics: dict[str, Any]
) -> list[Finding]:
    findings: list[Finding] = []
    words = _count_tokens(scan_body)
    paragraphs = _parse_paragraphs(scan_body)

    sentences: list[tuple[int, int, int]] = []  # start, end, tokens
    for match in _SENTENCE_CHUNK_RE.finditer(scan_body):
        chunk = match.group(0)
        tokens = _count_tokens(chunk)
        if tokens == 0:
            continue
        leading = len(chunk) - len(chunk.lstrip())
        start = match.start() + leading
        end = match.end() - (len(chunk) - len(chunk.rstrip()))
        sentences.append((start, end, tokens))

    metrics["body_words"] = words
    metrics["body_paragraphs"] = paragraphs
    metrics["body_sentences"] = len(sentences)
    metrics["max_sentence_words"] = max(
        (tokens for _, _, tokens in sentences), default=0
    )

    if words > cfg.body_words_high:
        sev = "medium"
    elif words > cfg.body_words_low:
        sev = "low"
    else:
        sev = None
    if sev:
        findings.append(
            Finding(
                rule="body-length",
                severity=sev,
                category="length",
                location="body",
                message=(
                    f"正文约 {words} 词（阈值：超过 {cfg.body_words_low} 提醒，"
                    f"超过 {cfg.body_words_high} 需修改）。"
                ),
                advice="围绕一个具体问题压缩正文，删去背景铺垫和泛泛的自我介绍；每句话都应推动对方理解或行动。",
                evidence=str(words),
            )
        )
    if paragraphs > cfg.paragraphs_high:
        sev = "medium"
    elif paragraphs > cfg.paragraphs_low:
        sev = "low"
    else:
        sev = None
    if sev:
        findings.append(
            Finding(
                rule="paragraph-count",
                severity=sev,
                category="length",
                location="body",
                message=(
                    f"正文共 {paragraphs} 段（阈值：超过 {cfg.paragraphs_low} 提醒，"
                    f"超过 {cfg.paragraphs_high} 需修改）。"
                ),
                advice="把零散短行合并成 2–4 段：开场观察、相关性、一个具体请求。",
                evidence=str(paragraphs),
            )
        )
    for start, end, tokens in sentences[:10]:
        if tokens > cfg.sentence_words_high:
            sev = "medium"
        elif tokens > cfg.sentence_words_low:
            sev = "low"
        else:
            continue
        evidence = _truncate(scan_body[start:end], 80)
        findings.append(
            Finding(
                rule="sentence-length",
                severity=sev,
                category="length",
                location=_loc("body", scan_body, start),
                message=(
                    f"本句约 {tokens} 词（阈值：超过 {cfg.sentence_words_low} 提醒，"
                    f"超过 {cfg.sentence_words_high} 需修改；中文按字计）。"
                ),
                advice="拆成两句，或删去从句和插入语，让主语和动作尽快出现。",
                evidence=evidence,
            )
        )
    return findings


def _spam_findings(
    region: str, original: str, scan: str, cfg: RuleConfig
) -> list[Finding]:
    candidates: list[tuple[int, int, str, str]] = []
    for severity, phrases in (("medium", cfg.spam_medium), ("low", cfg.spam_low)):
        for phrase in phrases:
            for start, end in _iter_matches(scan, phrase):
                candidates.append((start, end, severity, phrase))
    # Prefer stronger, then longer, then earlier matches when phrases overlap.
    candidates.sort(
        key=lambda item: (SEVERITY_ORDER[item[2]], -(item[1] - item[0]), item[0])
    )
    chosen: list[tuple[int, int, str, str]] = []
    for cand in candidates:
        if any(cand[0] < other[1] and other[0] < cand[1] for other in chosen):
            continue
        chosen.append(cand)
    chosen.sort(key=lambda item: item[0])

    findings: list[Finding] = []
    for start, end, severity, phrase in chosen[:20]:
        evidence = _truncate(original[start:end], 60)
        if severity == "medium":
            advice = (
                "改为具体、可核验的陈述（谁、解决了什么、有什么证据）；"
                "若这是产品名或必要表述，可用 --rules 替换词表。"
            )
        else:
            advice = "检查是否必要；若属于正常业务表达可保留，该条只是低优先级提醒。"
        findings.append(
            Finding(
                rule="spam-phrase",
                severity=severity,
                category="spam",
                location=_loc(region, original, start),
                message=(
                    f"命中推销/垃圾邮件高频措辞「{evidence}」（{severity}，"
                    "内置启发式词表；URL 不参与匹配）。"
                ),
                advice=advice,
                evidence=evidence,
            )
        )
    return findings


def _all_caps_finding(
    scan_subject: str,
    subject: str,
    scan_body: str,
    body: str,
    cfg: RuleConfig,
    metrics: dict[str, Any],
) -> list[Finding]:
    allow = {item.upper() for item in cfg.caps_allow}
    eligible = 0
    caps: list[tuple[str, str, str, int]] = []
    for region, scan in (("subject", scan_subject), ("body", scan_body)):
        for match in _TOKEN_RE.finditer(scan):
            token = match.group(0)
            if len(token) < 4 or token.upper() in allow:
                continue
            eligible += 1
            if token.isupper():
                caps.append(
                    (
                        token,
                        region,
                        subject if region == "subject" else body,
                        match.start(),
                    )
                )
    ratio = (len(caps) / eligible) if eligible else 0.0
    metrics["all_caps_count"] = len(caps)
    metrics["eligible_alpha_tokens"] = eligible
    metrics["all_caps_ratio"] = round(ratio, 4)

    if len(caps) < cfg.caps_min_tokens or eligible == 0:
        return []
    if ratio >= cfg.caps_ratio_high:
        sev = "medium"
    elif ratio >= cfg.caps_ratio_low:
        sev = "low"
    else:
        return []
    frequency: dict[str, int] = {}
    for token, _, _, _ in caps:
        frequency[token] = frequency.get(token, 0) + 1
    summary = ", ".join(
        f"{token}×{count}" if count > 1 else token for token, count in frequency.items()
    )
    first_token, first_region, first_text, first_pos = caps[0]
    return [
        Finding(
            rule="all-caps",
            severity=sev,
            category="style",
            location=_loc(first_region, first_text, first_pos),
            message=(
                f"全大写英文词占比 {ratio:.0%}（{len(caps)}/{eligible} 个 ≥4 字母的合格英文词；"
                f"已排除 URL 与 {len(allow)} 个缩写白名单；低≥{cfg.caps_ratio_low:.0%}、"
                f"高≥{cfg.caps_ratio_high:.0%}）。"
            ),
            advice="只保留真正需要强调的一个词或一个常见缩写；其余改回正常大小写，避免整段像在喊话。",
            evidence=_truncate(summary, 80),
        )
    ]


def _exclamation_findings(
    regions: list[tuple[str, str, str]], cfg: RuleConfig, metrics: dict[str, Any]
) -> list[Finding]:
    findings: list[Finding] = []
    run_count = 0
    for region, original, scan in regions:
        for match in _EXCL_RUN_RE.finditer(scan):
            length = match.end() - match.start()
            if length < cfg.excl_low_run:
                continue
            run_count += 1
            sev = "medium" if length >= cfg.excl_high_run else "low"
            findings.append(
                Finding(
                    rule="exclamation-run",
                    severity=sev,
                    category="style",
                    location=_loc(region, original, match.start()),
                    message=(
                        f"连续感叹号 ×{length}（{sev}；阈值：≥{cfg.excl_low_run} 提醒，"
                        f"≥{cfg.excl_high_run} 需修改）。"
                    ),
                    advice="连续感叹号显得用力；最多保留一个感叹号，其余改用句号或直接删去。",
                    evidence=original[match.start() : match.end()],
                )
            )
            if len(findings) >= 12:
                break
    metrics["exclamation_runs"] = run_count
    return findings


def _link_findings(
    subject_links: list[_Link],
    subject: str,
    body_links: list[_Link],
    body: str,
    cfg: RuleConfig,
    metrics: dict[str, Any],
) -> list[Finding]:
    entries: list[tuple[_Link, str, str]] = [
        (link, "subject", subject) for link in subject_links
    ] + [(link, "body", body) for link in body_links]
    total = len(entries)
    bare_count = sum(1 for link, _, _ in entries if link.bare)
    non_bare = total - bare_count
    metrics["links"] = total
    metrics["bare_links"] = bare_count
    findings: list[Finding] = []

    if total > cfg.links_high:
        sev = "medium"
    elif total > cfg.links_low:
        sev = "low"
    else:
        sev = None
    if sev:
        first_link, first_region, first_text = entries[0]
        findings.append(
            Finding(
                rule="link-count",
                severity=sev,
                category="links",
                location=_loc(first_region, first_text, first_link.start),
                message=(
                    f"共 {total} 个链接（阈值：超过 {cfg.links_low} 提醒，"
                    f"超过 {cfg.links_high} 需修改；含 Markdown/HTML/自动链接 {non_bare}、裸链接 {bare_count}）。"
                ),
                advice="只保留支撑主 CTA 的链接；次要链接移到签名、P.S. 或下一封邮件，降低注意力分散。",
                evidence=f"共 {total} 个链接",
            )
        )
    for link, region, text in entries:
        if not link.bare:
            continue
        url = _truncate(link.url, 100)
        findings.append(
            Finding(
                rule="bare-link",
                severity="low",
                category="links",
                location=_loc(region, text, link.start),
                message=f"裸链接（直接暴露完整 URL）：{url}",
                advice="给链接一个说明用途的锚文本（Markdown/HTML 锚链接），或把长 URL 换成简洁的短链接；纯文本场景下让链接单独成行并紧邻主 CTA。",
                evidence=url,
            )
        )
    return findings


def _cta_finding(
    scan_body: str, cfg: RuleConfig, metrics: dict[str, Any]
) -> list[Finding]:
    matched: list[tuple[int, str, str]] = []  # start, category, phrase
    for category, patterns in cfg.cta_categories.items():
        best: tuple[int, str] | None = None
        for phrase in patterns:
            for start, _end in _iter_matches(scan_body, phrase):
                if best is None or start < best[0]:
                    best = (start, phrase)
                break
        if best is not None:
            matched.append((best[0], category, best[1]))
    matched.sort(key=lambda item: item[0])
    metrics["cta_categories"] = [category for _, category, _ in matched]
    count = len(matched)
    if count >= cfg.cta_high:
        sev = "medium"
    elif count >= cfg.cta_low:
        sev = "low"
    else:
        return []
    labels = "、".join(
        _CTA_LABELS.get(category, category) for _, category, _ in matched
    )
    evidence = "；".join(
        f"{_CTA_LABELS.get(category, category)}（{phrase}）"
        for _, category, phrase in matched
    )
    first_start, first_category, _ = matched[0]
    return [
        Finding(
            rule="cta-conflict",
            severity=sev,
            category="cta",
            location=_loc("body", scan_body, first_start),
            message=(
                f"检测到 {count} 类可能并行的行动号召（CTA）：{labels}。"
                f"阈值：≥{cfg.cta_low} 类提醒，≥{cfg.cta_high} 类需修改。"
            ),
            advice="确定一个主 CTA（例如只约 15 分钟通话）；把“回复也行”“顺便下载”等次要动作降级为可选句或删去。",
            evidence=_truncate(evidence, 120),
        )
    ]


def _question_finding(
    scan_body: str, cfg: RuleConfig, metrics: dict[str, Any]
) -> list[Finding]:
    marks = [index for index, char in enumerate(scan_body) if char in "?？"]
    count = len(marks)
    metrics["questions"] = count
    if count >= cfg.questions_high:
        sev = "medium"
    elif count >= cfg.questions_low:
        sev = "low"
    else:
        return []
    return [
        Finding(
            rule="question-count",
            severity=sev,
            category="cta",
            location=_loc("body", scan_body, marks[0]),
            message=(
                f"正文出现 {count} 个问号（按问号计数，非语义问句识别；"
                f"阈值：≥{cfg.questions_low} 提醒，≥{cfg.questions_high} 需修改）。"
            ),
            advice="保留一个最关键的问题作为收尾；其他问句改成陈述或删去，避免对方不知先回答哪一个。",
            evidence="、".join("?" for _ in range(count)),
        )
    ]


def _compliance_findings(draft: Draft, body: str) -> list[Finding]:
    sender: Mapping[str, str] = draft.sender or {}
    name = sender.get("name", "").strip()
    email = sender.get("email", "").strip()
    address = sender.get("address", "").strip()
    unsubscribe_url = sender.get("unsubscribe_url", "").strip()
    findings: list[Finding] = []

    if not (name and _EMAIL_RE.match(email)):
        findings.append(
            Finding(
                rule="sender-identity",
                severity="info",
                category="compliance",
                location="metadata.sender",
                message="未在 sender 元数据中同时提供姓名与有效邮箱，无法确认收件人能否清楚识别发件人。",
                advice="如尚未补全，请在 JSON sender 中填写 name 与 email，并确认正文签名与之一致。仅为清单提醒。",
            )
        )
    lowered = body.lower()
    has_cue = unsubscribe_url or any(cue in lowered for cue in _OPT_OUT_CUES)
    if not has_cue:
        findings.append(
            Finding(
                rule="opt-out",
                severity="info",
                category="compliance",
                location="body",
                message="正文未出现退订/停止接收提示，sender.unsubscribe_url 也为空。",
                advice="可考虑加入清楚的退出方式（例如“回复 stop 即可不再接收”），或在邮件头放置退订链接。仅为启发式提醒，非法律意见。",
            )
        )
    has_address = (
        bool(address)
        or bool(_POSTAL_EN_RE.search(body))
        or bool(_POSTAL_ZH_RE.search(body))
    )
    if not has_address:
        findings.append(
            Finding(
                rule="postal-address",
                severity="info",
                category="compliance",
                location="metadata.sender 或 body",
                message="未发现实体邮寄地址（sender.address 或正文中的英文/中文街道地址）。",
                advice="如适用，请按所在司法辖区要求补全发件人实体地址，或填入 sender.address。仅为提醒，不构成法律意见。",
            )
        )
    return findings


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _resolve_placeholders(draft: Draft) -> tuple[str, str, list[str]]:
    subject, body = draft.subject, draft.body
    extras: list[str] = []
    if isinstance(draft.placeholders, Mapping):
        items = sorted(
            draft.placeholders.items(), key=lambda item: (-len(item[0]), item[0])
        )
        for token, value in items:
            subject = subject.replace(token, value)
            body = body.replace(token, value)
    elif isinstance(draft.placeholders, (list, tuple)):
        extras = list(draft.placeholders)
    return subject, body, extras


def check_draft(draft: Draft, config: RuleConfig | None = None) -> Report:
    """Lint one draft and return an explainable :class:`Report`."""
    cfg = config or RuleConfig()
    validate_draft(draft)

    subject_raw, body_raw, extra_tokens = _resolve_placeholders(draft)
    subject_link_list, subject_scan = _prepare_text(subject_raw)
    body_link_list, body_scan = _prepare_text(body_raw)

    findings: list[Finding] = []

    # Structure: empty fields and unresolved template tags.
    if not subject_raw.strip():
        findings.append(
            Finding(
                rule="empty-subject",
                severity="high",
                category="structure",
                location="subject",
                message="主题为空或只有空白字符。",
                advice="写入一个具体、可信的主题行：点明与收件人相关的问题、对象或结果，不要留空发送。",
            )
        )
    if not body_raw.strip():
        findings.append(
            Finding(
                rule="empty-body",
                severity="high",
                category="structure",
                location="body",
                message="正文为空或只有空白字符。",
                advice="补全正文：开场给出具体观察，用一两句说明相关性，并以一个明确请求收尾。",
            )
        )
    findings.extend(_merge_tag_findings("subject", subject_raw, extra_tokens, cfg))
    findings.extend(_merge_tag_findings("body", body_raw, extra_tokens, cfg))

    metrics: dict[str, Any] = {
        "subject_chars": len(subject_raw.strip()),
        "body_words": 0,
        "body_paragraphs": 0,
        "body_sentences": 0,
        "max_sentence_words": 0,
        "links": 0,
        "bare_links": 0,
        "all_caps_count": 0,
        "eligible_alpha_tokens": 0,
        "all_caps_ratio": 0.0,
        "exclamation_runs": 0,
        "questions": 0,
        "cta_categories": [],
    }

    findings.extend(_subject_length_finding(subject_raw, cfg))
    if body_raw.strip():
        findings.extend(_body_shape_findings(body_scan, cfg, metrics))
    else:
        # Still compute zeroed shape metrics from the whitespace-only scan.
        _body_shape_findings(body_scan, cfg, metrics)

    findings.extend(_spam_findings("subject", subject_raw, subject_scan, cfg))
    findings.extend(_spam_findings("body", body_raw, body_scan, cfg))
    findings.extend(
        _all_caps_finding(subject_scan, subject_raw, body_scan, body_raw, cfg, metrics)
    )
    findings.extend(
        _exclamation_findings(
            [("subject", subject_raw, subject_scan), ("body", body_raw, body_scan)],
            cfg,
            metrics,
        )
    )
    findings.extend(
        _link_findings(
            subject_link_list, subject_raw, body_link_list, body_raw, cfg, metrics
        )
    )
    findings.extend(_cta_finding(body_scan, cfg, metrics))
    findings.extend(_question_finding(body_scan, cfg, metrics))

    if draft.check_compliance:
        findings.extend(_compliance_findings(draft, body_raw))

    findings.sort(key=lambda finding: SEVERITY_ORDER[finding.severity])
    counts = {severity: 0 for severity in _SEVERITIES}
    for finding in findings:
        counts[finding.severity] += 1
    score = max(0, 100 - sum(DEDUCTIONS[finding.severity] for finding in findings))
    grade = next(letter for floor, letter in GRADE_BANDS if score >= floor)
    return Report(
        score=score,
        grade=grade,
        findings=tuple(findings),
        counts=counts,
        metrics=dict(metrics),
    )


def lint_text(
    subject: str,
    body: str,
    *,
    to: str | list[str] | tuple[str, ...] | None = None,
    placeholders: Mapping[str, str] | list[str] | tuple[str, ...] | None = None,
    sender: Mapping[str, str] | None = None,
    check_compliance: bool = False,
    config: RuleConfig | None = None,
) -> Report:
    """Convenience wrapper around :func:`check_draft` for in-process use."""
    return check_draft(
        Draft(
            subject=subject,
            body=body,
            to=to,
            placeholders=placeholders,
            sender=sender,
            check_compliance=check_compliance,
        ),
        config,
    )
