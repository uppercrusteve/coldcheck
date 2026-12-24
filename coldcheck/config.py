"""Rule thresholds and heuristic word lists for coldcheck.

Everything a user can tune lives in :class:`RuleConfig`.  Thresholds are
documented in README.md; ``RuleConfig.from_mapping`` validates a JSON object
passed through ``--rules`` and rejects unknown keys so typos never silently
change the meaning of a check.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any, Mapping


class ConfigError(ValueError):
    """Raised when a rules override file is not valid."""


# ---------------------------------------------------------------------------
# Built-in defaults.  These are short, hand-written heuristic lists, not a
# licensed third-party word table.  A phrase only matches as a whole phrase
# on text with URLs removed (see engine._phrase_regex).
# ---------------------------------------------------------------------------

DEFAULT_SPAM_MEDIUM: tuple[str, ...] = (
    "act now",
    "buy now",
    "order now",
    "limited time offer",
    "risk-free",
    "100% free",
    "click here",
    "no obligation",
    "cash bonus",
    "earn extra income",
    "congratulations",
    "winner",
    "call now",
    "apply now",
    "限时优惠",
    "立即抢购",
    "点击这里",
    "保证收益",
    "免费领取",
    "恭喜中奖",
)

DEFAULT_SPAM_LOW: tuple[str, ...] = (
    "urgent",
    "guaranteed",
    "exclusive deal",
    "special promotion",
    "amazing offer",
    "lowest price",
    "act fast",
    "last chance",
    "don't miss out",
    "best price",
    "incredible deal",
    "once in a lifetime",
    "best offer",
    "紧急",
    "最后机会",
    "错过不再",
    "史无前例",
)

# Common business/tech acronyms that are normally written in capitals.
# Tokens in this list are excluded from both numerator and denominator of the
# all-caps ratio.
DEFAULT_CAPS_ALLOW: tuple[str, ...] = (
    "AI",
    "ML",
    "LLM",
    "GPT",
    "API",
    "SDK",
    "CLI",
    "SQL",
    "CRM",
    "ERP",
    "SEO",
    "SEM",
    "SDR",
    "AE",
    "CSM",
    "CTO",
    "CEO",
    "CFO",
    "COO",
    "CMO",
    "CIO",
    "CISO",
    "VP",
    "SVP",
    "EVP",
    "ROI",
    "KPI",
    "OKR",
    "ETA",
    "ASAP",
    "FYI",
    "EOD",
    "EOW",
    "PDF",
    "CSV",
    "JSON",
    "YAML",
    "HTML",
    "CSS",
    "HTTP",
    "HTTPS",
    "URL",
    "URI",
    "UTC",
    "GMT",
    "PST",
    "EST",
    "CET",
    "USD",
    "EUR",
    "GBP",
    "RFP",
    "RFQ",
    "RFI",
    "MVP",
    "NPS",
    "ARR",
    "MRR",
    "LTV",
    "CAC",
    "ICP",
    "GTM",
    "MCP",
    "AWS",
    "GCP",
    "IBM",
    "SAP",
    "UPS",
    "DHL",
    "USA",
    "UK",
    "EU",
    "NASA",
    "MIT",
    "IEEE",
    "GDPR",
    "SOC",
    "HIPAA",
    "PCI",
    "SAAS",
    "B2B",
    "B2C",
)

# Square-bracket merge labels recognised as unresolved placeholders.
DEFAULT_PLACEHOLDER_LABELS: tuple[str, ...] = (
    "Name",
    "First Name",
    "FirstName",
    "Last Name",
    "LastName",
    "Full Name",
    "Company",
    "Company Name",
    "CompanyName",
    "Job Title",
    "JobTitle",
    "Title",
    "Role",
    "Email",
    "Phone",
    "City",
    "Country",
    "Account",
    "Recipient",
    "Recipient Name",
    "Your Name",
    "Sender Name",
)

# Each category describes one *kind* of ask.  Synonyms live in the same
# category so "book a call" + "schedule a demo" count once, not twice.
DEFAULT_CTA_CATEGORIES: dict[str, tuple[str, ...]] = {
    "call": (
        "book a call",
        "book a demo",
        "book a time",
        "schedule a call",
        "schedule a demo",
        "schedule time",
        "set up a call",
        "jump on a call",
        "hop on a call",
        "grab time",
        "request a demo",
        "预约通话",
        "预约演示",
        "约个时间",
    ),
    "reply": (
        "reply to this email",
        "reply to this message",
        "just reply",
        "let me know",
        "get back to me",
        "drop me a line",
        "回复邮件",
        "直接回复",
        "回信",
        "告诉我",
    ),
    "click": (
        "click here",
        "click the link",
        "open this link",
        "点击这里",
        "点击链接",
        "戳这里",
    ),
    "signup": (
        "sign up",
        "register now",
        "register for",
        "注册",
        "报名",
    ),
    "download": (
        "download the guide",
        "download our",
        "download the report",
        "download now",
        "下载",
    ),
    "purchase": (
        "buy now",
        "order now",
        "apply now",
        "claim your",
        "立即购买",
        "立即下单",
        "立即领取",
    ),
    "start": (
        "get started",
        "start your free trial",
        "start a free trial",
        "开始试用",
        "立即体验",
    ),
}


_INT_KEYS: dict[str, int] = {
    "subject_low": 0,
    "subject_high": 0,
    "body_words_low": 0,
    "body_words_high": 0,
    "paragraphs_low": 0,
    "paragraphs_high": 0,
    "sentence_words_low": 0,
    "sentence_words_high": 0,
    "links_low": 0,
    "links_high": 0,
    "excl_low_run": 1,
    "excl_high_run": 1,
    "cta_low": 1,
    "cta_high": 1,
    "questions_low": 1,
    "questions_high": 1,
    "caps_min_tokens": 1,
}

_RATIO_KEYS = ("caps_ratio_low", "caps_ratio_high")

_LIST_KEYS = (
    "spam_medium",
    "spam_low",
    "caps_allow",
    "placeholder_labels",
)

_LOW_HIGH_PAIRS = (
    ("subject_low", "subject_high"),
    ("body_words_low", "body_words_high"),
    ("paragraphs_low", "paragraphs_high"),
    ("sentence_words_low", "sentence_words_high"),
    ("links_low", "links_high"),
    ("excl_low_run", "excl_high_run"),
    ("cta_low", "cta_high"),
    ("questions_low", "questions_high"),
    ("caps_ratio_low", "caps_ratio_high"),
)

ALLOWED_KEYS: tuple[str, ...] = (
    *_INT_KEYS.keys(),
    *_RATIO_KEYS,
    *_LIST_KEYS,
    "cta_categories",
)


@dataclass(frozen=True)
class RuleConfig:
    """All tunable thresholds, ratios and heuristic phrases."""

    # Length limits are inclusive upper bounds for "not flagged":
    # a value strictly greater than *_low is low, strictly greater than
    # *_high is medium (subject/body words/paragraphs/sentence words/links).
    subject_low: int = 60
    subject_high: int = 80
    body_words_low: int = 180
    body_words_high: int = 300
    paragraphs_low: int = 6
    paragraphs_high: int = 10
    sentence_words_low: int = 32
    sentence_words_high: int = 55
    links_low: int = 2
    links_high: int = 4

    # Consecutive exclamation marks: run >= low is low, run >= high is medium.
    excl_low_run: int = 2
    excl_high_run: int = 3

    # Distinct CTA categories: count >= low is low, count >= high is medium.
    cta_low: int = 2
    cta_high: int = 3

    # Question marks in the body: count >= low is low, >= high is medium.
    questions_low: int = 3
    questions_high: int = 5

    # All-caps ratio: caps/eligible >= low is low, >= high is medium,
    # provided at least caps_min_tokens all-caps tokens exist.
    caps_ratio_low: float = 0.25
    caps_ratio_high: float = 0.5
    caps_min_tokens: int = 2

    spam_medium: tuple[str, ...] = DEFAULT_SPAM_MEDIUM
    spam_low: tuple[str, ...] = DEFAULT_SPAM_LOW
    caps_allow: tuple[str, ...] = DEFAULT_CAPS_ALLOW
    placeholder_labels: tuple[str, ...] = DEFAULT_PLACEHOLDER_LABELS
    cta_categories: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: dict(DEFAULT_CTA_CATEGORIES)
    )

    def __post_init__(self) -> None:
        # Accept plain lists/dicts from library callers and freeze them into
        # tuples so a RuleConfig cannot be mutated through a nested list.
        for name in _LIST_KEYS:
            value = getattr(self, name)
            if isinstance(value, list):
                object.__setattr__(self, name, tuple(value))
        if isinstance(self.cta_categories, Mapping):
            normalized = {
                key: tuple(value) if isinstance(value, list) else value
                for key, value in self.cta_categories.items()
            }
            object.__setattr__(self, "cta_categories", normalized)
        for name in _INT_KEYS:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ConfigError(f"规则 {name} 必须是整数")
            if value < _INT_KEYS[name]:
                raise ConfigError(f"规则 {name} 不能小于 {_INT_KEYS[name]}")
        for name in _RATIO_KEYS:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ConfigError(f"规则 {name} 必须是 0 到 1 之间的数字")
            if not 0 <= float(value) <= 1:
                raise ConfigError(f"规则 {name} 必须在 0 到 1 之间")
        for low, high in _LOW_HIGH_PAIRS:
            if getattr(self, low) > getattr(self, high):
                raise ConfigError(f"规则 {low} 不能大于 {high}")
        for name in _LIST_KEYS:
            value = getattr(self, name)
            if not isinstance(value, tuple) or any(
                not isinstance(item, str) or not item.strip() for item in value
            ):
                raise ConfigError(f"规则 {name} 必须是非空字符串列表")
        if not isinstance(self.cta_categories, Mapping):
            raise ConfigError("规则 cta_categories 必须是 {类别: [短语, ...]} 对象")
        for category, patterns in self.cta_categories.items():
            if not isinstance(category, str) or not category.strip():
                raise ConfigError("cta_categories 的类别名必须是非空字符串")
            if not isinstance(patterns, tuple) or any(
                not isinstance(item, str) or not item.strip() for item in patterns
            ):
                raise ConfigError(f"cta_categories[{category!r}] 必须是非空字符串列表")

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "RuleConfig":
        """Build a config from a JSON object, replacing only supplied keys."""
        if not isinstance(data, Mapping):
            raise ConfigError("规则配置必须是 JSON 对象")
        unknown = [key for key in data if key not in ALLOWED_KEYS]
        if unknown:
            raise ConfigError("未知规则键: " + ", ".join(sorted(map(str, unknown))))
        values: dict[str, Any] = {}
        for name in _INT_KEYS:
            if name in data:
                value = data[name]
                if isinstance(value, bool) or not isinstance(value, int):
                    raise ConfigError(f"规则 {name} 必须是整数")
                values[name] = value
        for name in _RATIO_KEYS:
            if name in data:
                value = data[name]
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ConfigError(f"规则 {name} 必须是 0 到 1 之间的数字")
                values[name] = float(value)
        for name in _LIST_KEYS:
            if name in data:
                values[name] = _string_tuple(data[name], name)
        if "cta_categories" in data:
            raw = data["cta_categories"]
            if not isinstance(raw, Mapping):
                raise ConfigError("规则 cta_categories 必须是 {类别: [短语, ...]} 对象")
            categories: dict[str, tuple[str, ...]] = {}
            for category, patterns in raw.items():
                if not isinstance(category, str) or not category.strip():
                    raise ConfigError("cta_categories 的类别名必须是非空字符串")
                categories[category.strip()] = _string_tuple(
                    patterns, f"cta_categories[{category!r}]"
                )
            values["cta_categories"] = categories
        return cls(**values)

    def to_mapping(self) -> dict[str, Any]:
        """Return a JSON-serialisable snapshot (useful in tests/docs)."""
        result: dict[str, Any] = {}
        for item in fields(self):
            value = getattr(self, item.name)
            if isinstance(value, tuple):
                result[item.name] = list(value)
            elif isinstance(value, Mapping):
                result[item.name] = {
                    key: list(patterns) for key, patterns in value.items()
                }
            else:
                result[item.name] = value
        return result


def _string_tuple(value: Any, name: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise ConfigError(f"规则 {name} 必须是字符串列表")
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(f"规则 {name} 只能包含非空字符串")
        text = item.strip()
        if text not in cleaned:
            cleaned.append(text)
    return tuple(cleaned)
