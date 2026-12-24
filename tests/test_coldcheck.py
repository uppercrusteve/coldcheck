"""Unit tests for coldcheck.  Run with: python -m unittest discover -s tests -t . -v"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from coldcheck import (  # noqa: E402
    DEDUCTIONS,
    Draft,
    DraftError,
    RuleConfig,
    check_draft,
    lint_text,
)
from coldcheck.cli import main as cli_main  # noqa: E402
from coldcheck.config import ConfigError  # noqa: E402
from coldcheck.engine import validate_draft  # noqa: E402


PERFECT_SUBJECT = "Quick question about onboarding handoffs"
PERFECT_BODY = """Hi Maya,

I noticed Acme's support team is hiring three onboarding specialists this quarter. New hires often spend weeks learning where handoffs break.

We help revenue teams map those handoffs in a shared workspace, without replacing their CRM. Would a 20-minute call next week be useful?

Best,
Alex Rivera"""

CLEAN_SHORT_BODY = "Hope your week is going well."


def rules(report, rule_id):
    return [finding for finding in report.findings if finding.rule == rule_id]


def word_sentences(total_words, words_per_sentence=10):
    """Lowercase filler with short sentences; single paragraph."""
    pieces = []
    remaining = total_words
    while remaining > 0:
        take = min(words_per_sentence, remaining)
        pieces.append(" ".join(["alpha"] * take) + ".")
        remaining -= take
    return " ".join(pieces)


def run_cli(*args, stdin_bytes=None, timeout=60):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    completed = subprocess.run(
        [sys.executable, "-m", "coldcheck", *args],
        input=stdin_bytes,
        capture_output=True,
        cwd=str(ROOT),
        env=env,
        timeout=timeout,
    )
    return (
        completed.returncode,
        completed.stdout.decode("utf-8", errors="replace"),
        completed.stderr.decode("utf-8", errors="replace"),
    )


class CLITestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write_text(self, name, text, encoding="utf-8"):
        path = self.tmp / name
        path.write_bytes(text.encode(encoding) if isinstance(text, str) else text)
        return str(path)

    def write_json(self, name, obj):
        return self.write_text(name, json.dumps(obj, ensure_ascii=False))

    def draft_file(self, name="draft.json", **overrides):
        data = {"subject": PERFECT_SUBJECT, "body": PERFECT_BODY}
        data.update(overrides)
        return self.write_json(name, data)


class PerfectDraftTests(unittest.TestCase):
    def test_perfect_draft_scores_100_grade_a_and_exits_0(self):
        report = lint_text(PERFECT_SUBJECT, PERFECT_BODY)
        self.assertEqual(report.findings, ())
        self.assertEqual(report.score, 100)
        self.assertEqual(report.grade, "A")
        self.assertEqual(report.exit_code, 0)
        self.assertTrue(report.ok)
        self.assertEqual(report.counts, {"high": 0, "medium": 0, "low": 0, "info": 0})
        self.assertEqual(report.metrics["subject_chars"], 40)
        self.assertEqual(report.metrics["body_paragraphs"], 4)
        self.assertGreater(report.metrics["body_words"], 30)
        self.assertEqual(report.metrics["links"], 0)
        payload = report.to_dict()
        self.assertEqual(payload["score"], 100)
        self.assertEqual(payload["grade"], "A")
        self.assertEqual(payload["findings"], [])
        self.assertEqual(payload["exit_code"], 0)
        json.dumps(payload, ensure_ascii=False)

    def test_check_draft_and_lint_text_agree(self):
        draft = Draft(subject=PERFECT_SUBJECT, body=PERFECT_BODY)
        self.assertEqual(
            check_draft(draft).to_dict(),
            lint_text(PERFECT_SUBJECT, PERFECT_BODY).to_dict(),
        )

    def test_same_input_gives_same_output(self):
        first = lint_text(PERFECT_SUBJECT, PERFECT_BODY + " Thanks!!!")
        second = lint_text(PERFECT_SUBJECT, PERFECT_BODY + " Thanks!!!")
        self.assertEqual(first.to_dict(), second.to_dict())


class StructureAndPlaceholderTests(unittest.TestCase):
    def test_empty_subject_and_body_are_high(self):
        report = lint_text("", "")
        subject = rules(report, "empty-subject")
        body = rules(report, "empty-body")
        self.assertEqual(len(subject), 1)
        self.assertEqual(len(body), 1)
        self.assertEqual(subject[0].severity, "high")
        self.assertEqual(body[0].severity, "high")
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(report.score, 40)
        self.assertEqual(report.grade, "D")

    def test_whitespace_only_subject_is_high_but_body_can_be_clean(self):
        report = lint_text(" \n\t ", PERFECT_BODY)
        self.assertEqual([f.rule for f in report.findings], ["empty-subject"])
        self.assertEqual(report.findings[0].severity, "high")
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(report.metrics["subject_chars"], 0)

    def test_unresolved_double_brace_and_square_bracket_tags_are_high(self):
        report = lint_text(
            "Question for [Name]",
            "Hi {{first_name}}, welcome to [Company]. {{company_name}}",
        )
        tags = rules(report, "merge-tag")
        self.assertEqual(len(tags), 4)
        self.assertTrue(all(f.severity == "high" for f in tags))
        self.assertTrue(all(f.advice for f in tags))
        self.assertEqual(
            [f.evidence for f in tags],
            ["[Name]", "{{first_name}}", "[Company]", "{{company_name}}"],
        )
        self.assertEqual(tags[0].location, "subject@1:14")
        self.assertEqual(tags[1].location, "body@1:4")
        self.assertEqual(report.exit_code, 1)

    def test_merge_labels_are_case_insensitive_and_allow_inner_spacing(self):
        report = lint_text(
            "Quick note", "Hello [first name], see {{ company_name }} and [FIRSTNAME]."
        )
        tags = rules(report, "merge-tag")
        self.assertEqual(len(tags), 3)
        self.assertTrue(all(f.severity == "high" for f in tags))

    def test_square_bracket_merge_label_ignores_safe_label_names(self):
        report = lint_text(
            "Quick note", "Please review [PDF] and [Demo] before Friday, [Recipient]."
        )
        tags = rules(report, "merge-tag")
        self.assertEqual([f.evidence for f in tags], ["[Recipient]"])
        self.assertFalse(
            any("[PDF]" in f.evidence or "[Demo]" in f.evidence for f in tags)
        )

    def test_markdown_anchor_named_like_a_label_is_not_a_merge_tag(self):
        report = lint_text(
            "Quick note", "See [Company](https://example.com/about) for context."
        )
        self.assertEqual(rules(report, "merge-tag"), [])
        self.assertEqual(report.findings, ())
        self.assertEqual(report.metrics["links"], 1)
        self.assertEqual(report.metrics["bare_links"], 0)
        self.assertEqual(report.score, 100)

    def test_escaped_square_brackets_are_not_merge_tags(self):
        report = lint_text(
            "Quick note", r"Use \[Name\] literally in the template notes."
        )
        self.assertEqual(rules(report, "merge-tag"), [])

    def test_placeholders_mapping_is_substituted_literally(self):
        draft = Draft(
            subject="Question for {{first_name}} at [Company]",
            body="Hi {{first_name}}, I have one idea for [Company].",
            placeholders={"[Company]": "Acme", "{{first_name}}": "Maya"},
        )
        report = check_draft(draft)
        self.assertEqual(rules(report, "merge-tag"), [])
        self.assertEqual(report.findings, ())
        self.assertEqual(report.score, 100)

    def test_placeholders_list_adds_custom_unresolved_tokens(self):
        draft = Draft(
            subject="Quick note",
            body="Hello <RECIPIENT>, your <ORDER_ID> is ready.",
            placeholders=["<RECIPIENT>", "<ORDER_ID>"],
        )
        report = check_draft(draft)
        tags = rules(report, "merge-tag")
        self.assertEqual([f.evidence for f in tags], ["<RECIPIENT>", "<ORDER_ID>"])
        self.assertTrue(all(f.severity == "high" for f in tags))
        clean = check_draft(
            Draft(
                subject="Quick note",
                body="Hello Maya, your order is ready.",
                placeholders=["<ORDER_ID>"],
            )
        )
        self.assertEqual(clean.findings, ())

    def test_mapping_substitution_can_eliminate_high_tag_and_lower_exit(self):
        raw = check_draft(
            Draft(
                subject="Quick note",
                body="Hi {{first_name}}, quick idea for your team.",
            )
        )
        resolved = check_draft(
            Draft(
                subject="Quick note",
                body="Hi {{first_name}}, quick idea for your team.",
                placeholders={"{{first_name}}": "Maya"},
            )
        )
        self.assertEqual(raw.exit_code, 1)
        self.assertEqual(resolved.exit_code, 0)
        self.assertEqual(resolved.score, 100)


class SubjectLengthTests(unittest.TestCase):
    def test_subject_length_boundaries_60_and_80(self):
        self.assertEqual(rules(lint_text("a" * 60, PERFECT_BODY), "subject-length"), [])
        at_61 = rules(lint_text("a" * 61, PERFECT_BODY), "subject-length")
        self.assertEqual(
            [(f.severity, f.location) for f in at_61], [("low", "subject")]
        )
        self.assertEqual(at_61[0].evidence, "a" * 61)
        at_80 = lint_text("a" * 80, PERFECT_BODY)
        self.assertEqual([f.severity for f in rules(at_80, "subject-length")], ["low"])
        self.assertEqual(at_80.exit_code, 0)
        self.assertEqual(at_80.score, 95)
        at_81 = lint_text("a" * 81, PERFECT_BODY)
        self.assertEqual(
            [f.severity for f in rules(at_81, "subject-length")], ["medium"]
        )
        self.assertEqual(at_81.exit_code, 1)
        self.assertEqual(at_81.score, 85)

    def test_subject_length_counts_unicode_code_points_not_bytes(self):
        report = lint_text("好" * 61, PERFECT_BODY)
        found = rules(report, "subject-length")
        self.assertEqual([f.severity for f in found], ["low"])
        self.assertEqual(report.metrics["subject_chars"], 61)
        self.assertEqual(
            rules(lint_text("😀" * 60, PERFECT_BODY), "subject-length"), []
        )
        self.assertEqual(
            [
                f.severity
                for f in rules(lint_text("😀" * 81, PERFECT_BODY), "subject-length")
            ],
            ["medium"],
        )

    def test_subject_outer_whitespace_is_not_counted(self):
        report = lint_text("   " + "a" * 60 + "  \n", PERFECT_BODY)
        self.assertEqual(report.metrics["subject_chars"], 60)
        self.assertEqual(rules(report, "subject-length"), [])


class SpamAndStyleTests(unittest.TestCase):
    def test_strong_spam_phrase_is_medium_and_fails(self):
        report = lint_text(
            "Quick note", "Act now to claim your cash bonus before Friday."
        )
        spam = rules(report, "spam-phrase")
        self.assertGreaterEqual(len(spam), 2)
        self.assertTrue(all(f.severity == "medium" for f in spam))
        self.assertIn("Act now", [f.evidence for f in spam])
        self.assertIn("cash bonus", [f.evidence for f in spam])
        self.assertEqual(spam[0].location, "body@1:1")
        self.assertEqual(report.exit_code, 1)

    def test_soft_spam_phrase_is_only_low_and_passes(self):
        report = lint_text(
            "Renewal timeline", "This is an urgent note about your renewal timeline."
        )
        spam = rules(report, "spam-phrase")
        self.assertEqual(len(spam), 1)
        self.assertEqual(spam[0].severity, "low")
        self.assertEqual(spam[0].evidence, "urgent")
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.score, 95)

    def test_spam_does_not_fire_on_product_names_or_urls(self):
        report = lint_text(
            "Quick integration note",
            "We use FreeAgent and ClickUp to manage renewals. "
            "Details: https://example.com/act-now/limited-time-offer?ref=cash-bonus",
        )
        self.assertEqual(rules(report, "spam-phrase"), [])
        self.assertEqual([f.rule for f in report.findings], ["bare-link"])
        self.assertEqual(report.exit_code, 0)

    def test_spam_matches_whole_phrases_not_fragments(self):
        report = lint_text(
            "Quick integration note",
            "Winnerbase and FreeAgent help teams act on feedback urgently.",
        )
        self.assertEqual(rules(report, "spam-phrase"), [])
        self.assertEqual(report.score, 100)

    def test_spam_works_inside_subject_and_unicode(self):
        report = lint_text("限时优惠：本周截止", "名额有限，欢迎了解。")
        spam = rules(report, "spam-phrase")
        self.assertEqual(len(spam), 1)
        self.assertEqual(spam[0].severity, "medium")
        self.assertEqual(spam[0].evidence, "限时优惠")
        self.assertEqual(spam[0].location, "subject@1:1")
        self.assertEqual(report.exit_code, 1)

    def test_all_caps_ratio_exact_low_boundary_25_percent(self):
        report = lint_text("FREE OFFER alpha beta", "gamma delta epsilon zeta")
        self.assertEqual(report.metrics["all_caps_count"], 2)
        self.assertEqual(report.metrics["eligible_alpha_tokens"], 8)
        self.assertEqual(report.metrics["all_caps_ratio"], 0.25)
        caps = rules(report, "all-caps")
        self.assertEqual([f.severity for f in caps], ["low"])
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(caps[0].location, "subject@1:1")
        self.assertIn("FREE", caps[0].evidence)

    def test_all_caps_below_25_percent_is_not_flagged(self):
        report = lint_text(
            "FREE OFFER alpha beta", "gamma delta epsilon zeta omega theta"
        )
        self.assertEqual(report.metrics["all_caps_count"], 2)
        self.assertEqual(report.metrics["eligible_alpha_tokens"], 10)
        self.assertEqual(rules(report, "all-caps"), [])
        self.assertEqual(report.score, 100)

    def test_all_caps_exact_medium_boundary_50_percent(self):
        report = lint_text("FREE OFFER alpha beta", "ok go")
        self.assertEqual(report.metrics["eligible_alpha_tokens"], 4)
        self.assertEqual(report.metrics["all_caps_ratio"], 0.5)
        caps = rules(report, "all-caps")
        self.assertEqual([f.severity for f in caps], ["medium"])
        self.assertEqual(report.exit_code, 1)

    def test_all_caps_requires_two_caps_tokens(self):
        report = lint_text("HUBSPOT alpha beta gamma delta epsilon", "ok go")
        self.assertEqual(report.metrics["all_caps_count"], 1)
        self.assertEqual(rules(report, "all-caps"), [])
        self.assertEqual(report.score, 100)

    def test_common_acronyms_are_excluded_from_all_caps_ratio(self):
        report = lint_text(
            "CRM API for sales",
            "The JSON SDK and HTML CSS workflow for our CRM team works well.",
        )
        self.assertEqual(report.metrics["all_caps_count"], 0)
        self.assertEqual(rules(report, "all-caps"), [])
        self.assertEqual(report.exit_code, 0)

    def test_exclamation_run_boundaries_halfwidth(self):
        self.assertEqual(
            rules(lint_text("Quick note", "Thanks!"), "exclamation-run"), []
        )
        low = lint_text("Quick note", "Thanks!!")
        self.assertEqual([f.severity for f in rules(low, "exclamation-run")], ["low"])
        self.assertEqual(low.exit_code, 0)
        high = lint_text("Quick note", "Thanks!!!")
        found = rules(high, "exclamation-run")
        self.assertEqual([f.severity for f in found], ["medium"])
        self.assertEqual(found[0].location, "body@1:7")
        self.assertEqual(found[0].evidence, "!!!")
        self.assertEqual(high.exit_code, 1)

    def test_exclamation_run_fullwidth_and_mixed(self):
        low = lint_text("进展同步", "谢谢！！")
        self.assertEqual([f.severity for f in rules(low, "exclamation-run")], ["low"])
        self.assertEqual(low.exit_code, 0)
        high = lint_text("进展同步", "太棒了！？！")  # single marks only
        self.assertEqual(rules(high, "exclamation-run"), [])
        mixed = lint_text("进展同步", "太好了!！！")
        found = rules(mixed, "exclamation-run")
        self.assertEqual(
            [(f.severity, f.evidence) for f in found], [("medium", "!！！")]
        )


class LinksAndCtaTests(unittest.TestCase):
    def test_three_links_are_low_and_bare_links_are_low(self):
        report = lint_text(
            "Quick note",
            "See https://example.com/a and https://example.com/b and https://example.com/c for details.",
        )
        count = rules(report, "link-count")
        bare = rules(report, "bare-link")
        self.assertEqual([f.severity for f in count], ["low"])
        self.assertEqual(len(bare), 3)
        self.assertTrue(all(f.severity == "low" for f in bare))
        self.assertEqual(
            [f.evidence for f in bare],
            ["https://example.com/a", "https://example.com/b", "https://example.com/c"],
        )
        self.assertEqual(report.metrics["links"], 3)
        self.assertEqual(report.metrics["bare_links"], 3)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.score, 80)
        self.assertEqual(report.grade, "B")

    def test_five_links_are_medium(self):
        urls = " ".join(f"https://example.com/{index}" for index in range(5))
        report = lint_text("Quick note", f"Links: {urls}")
        self.assertEqual([f.severity for f in rules(report, "link-count")], ["medium"])
        self.assertEqual(len(rules(report, "bare-link")), 5)
        self.assertEqual(report.metrics["links"], 5)
        self.assertEqual(report.exit_code, 1)

    def test_two_links_do_not_trigger_link_count(self):
        report = lint_text(
            "Quick note", "See https://example.com/a and https://example.com/b."
        )
        self.assertEqual(rules(report, "link-count"), [])
        self.assertEqual(len(rules(report, "bare-link")), 2)
        self.assertEqual(report.exit_code, 0)

    def test_markdown_html_and_autolink_are_not_bare(self):
        body = (
            "See [the guide](https://example.com/guide), <https://example.com/faq>, "
            'and <a href="https://example.com/demo">the demo</a>.'
        )
        report = lint_text("Quick note", body)
        self.assertEqual(report.metrics["links"], 3)
        self.assertEqual(report.metrics["bare_links"], 0)
        self.assertEqual(rules(report, "bare-link"), [])
        self.assertEqual([f.severity for f in rules(report, "link-count")], ["low"])
        self.assertEqual(report.exit_code, 0)

    def test_raw_url_trailing_punctuation_and_parenthesis_are_trimmed(self):
        report = lint_text(
            "Quick note",
            "Details at https://example.com/path. Or (https://example.com/other) now.",
        )
        self.assertEqual(
            [f.evidence for f in rules(report, "bare-link")],
            ["https://example.com/path", "https://example.com/other"],
        )
        self.assertEqual(report.metrics["links"], 2)

    def test_www_link_is_bare(self):
        report = lint_text("Quick note", "Visit www.example.com today.")
        bare = rules(report, "bare-link")
        self.assertEqual([f.evidence for f in bare], ["www.example.com"])
        self.assertEqual(report.exit_code, 0)

    def test_link_markup_is_not_counted_as_words_or_spam(self):
        report = lint_text(
            "Quick note", "[the guide](https://example.com/act-now) is the page."
        )
        self.assertEqual(rules(report, "spam-phrase"), [])
        self.assertEqual(report.metrics["links"], 1)
        self.assertEqual(report.metrics["bare_links"], 0)
        # Anchor text is visible copy and is still checked; only the URL
        # destination/slug is masked.
        visible = lint_text(
            "Quick note", "[limited time offer](https://example.com/guide) is the page."
        )
        self.assertEqual(
            [(f.severity, f.evidence) for f in rules(visible, "spam-phrase")],
            [("medium", "limited time offer")],
        )

    def test_cta_two_categories_low_passes(self):
        report = lint_text("Quick note", "Book a call or just reply to this email.")
        cta = rules(report, "cta-conflict")
        self.assertEqual([f.severity for f in cta], ["low"])
        self.assertEqual(report.metrics["cta_categories"], ["call", "reply"])
        self.assertIn("book a call", cta[0].evidence)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.score, 95)

    def test_cta_three_categories_medium_fails(self):
        report = lint_text(
            "Quick note",
            "Book a call today. Or download our guide. Also reply to this email.",
        )
        cta = rules(report, "cta-conflict")
        self.assertEqual([f.severity for f in cta], ["medium"])
        self.assertEqual(
            report.metrics["cta_categories"], ["call", "download", "reply"]
        )
        self.assertEqual(cta[0].location, "body@1:1")
        self.assertEqual(report.exit_code, 1)

    def test_cta_synonyms_in_one_category_count_once(self):
        report = lint_text(
            "Quick note", "Book a call or schedule a demo with our team."
        )
        self.assertEqual(report.metrics["cta_categories"], ["call"])
        self.assertEqual(rules(report, "cta-conflict"), [])
        self.assertEqual(report.score, 100)

    def test_question_count_low_boundary_three(self):
        report = lint_text(
            "Rollout questions",
            "How is the rollout going? Who owns the handoff? What does success look like?",
        )
        questions = rules(report, "question-count")
        self.assertEqual(report.metrics["questions"], 3)
        self.assertEqual([f.severity for f in questions], ["low"])
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.score, 95)

    def test_question_count_below_threshold_two(self):
        report = lint_text(
            "Rollout questions", "How is the rollout going? Who owns the handoff?"
        )
        self.assertEqual(report.metrics["questions"], 2)
        self.assertEqual(report.findings, ())
        self.assertEqual(report.score, 100)

    def test_question_count_medium_boundary_five(self):
        body = "Who owns onboarding? Where do handoffs break? When do new reps ramp? What blocks handoffs? Which team owns the queue?"
        report = lint_text("Rollout questions", body)
        self.assertEqual(report.metrics["questions"], 5)
        self.assertEqual(
            [f.severity for f in rules(report, "question-count")], ["medium"]
        )
        self.assertEqual(report.exit_code, 1)

    def test_question_marks_fullwidth_are_counted(self):
        report = lint_text("进展同步", "进展如何？谁负责交接？什么时候上线？")
        self.assertEqual(report.metrics["questions"], 3)
        self.assertEqual([f.severity for f in rules(report, "question-count")], ["low"])
        self.assertEqual(report.exit_code, 0)


class BodyShapeTests(unittest.TestCase):
    def test_body_word_count_boundaries_180_and_300(self):
        at_180 = lint_text("Progress check", word_sentences(180))
        self.assertEqual(at_180.metrics["body_words"], 180)
        self.assertEqual(at_180.findings, ())
        self.assertEqual(at_180.score, 100)
        at_181 = lint_text("Progress check", word_sentences(181))
        self.assertEqual(at_181.metrics["body_words"], 181)
        self.assertEqual([f.severity for f in rules(at_181, "body-length")], ["low"])
        self.assertEqual(at_181.exit_code, 0)
        self.assertEqual(at_181.score, 95)
        at_300 = lint_text("Progress check", word_sentences(300))
        self.assertEqual([f.severity for f in rules(at_300, "body-length")], ["low"])
        at_301 = lint_text("Progress check", word_sentences(301))
        self.assertEqual(at_301.metrics["body_words"], 301)
        self.assertEqual([f.severity for f in rules(at_301, "body-length")], ["medium"])
        self.assertEqual(at_301.exit_code, 1)
        self.assertEqual(at_301.score, 85)

    def test_paragraph_count_boundaries_6_and_10(self):
        def paragraphs(count):
            return "\n\n".join(["Short note."] * count)

        at_6 = lint_text("Progress check", paragraphs(6))
        self.assertEqual(at_6.metrics["body_paragraphs"], 6)
        self.assertEqual(at_6.findings, ())
        at_7 = lint_text("Progress check", paragraphs(7))
        self.assertEqual(at_7.metrics["body_paragraphs"], 7)
        self.assertEqual([f.severity for f in rules(at_7, "paragraph-count")], ["low"])
        self.assertEqual(at_7.exit_code, 0)
        at_10 = lint_text("Progress check", paragraphs(10))
        self.assertEqual([f.severity for f in rules(at_10, "paragraph-count")], ["low"])
        at_11 = lint_text("Progress check", paragraphs(11))
        self.assertEqual(
            [f.severity for f in rules(at_11, "paragraph-count")], ["medium"]
        )
        self.assertEqual(at_11.exit_code, 1)

    def test_soft_wrapped_lines_form_one_paragraph(self):
        body = "This is one paragraph\nwrapped across two lines.\n\nThis is a second paragraph."
        report = lint_text("Progress check", body)
        self.assertEqual(report.metrics["body_paragraphs"], 2)
        self.assertEqual(rules(report, "paragraph-count"), [])

    def test_sentence_length_boundaries_32_and_55(self):
        def sentence(tokens):
            return " ".join(["alpha"] * tokens) + "."

        at_32 = lint_text("Progress check", sentence(32))
        self.assertEqual(at_32.metrics["max_sentence_words"], 32)
        self.assertEqual(at_32.findings, ())
        at_33 = lint_text("Progress check", sentence(33))
        found = rules(at_33, "sentence-length")
        self.assertEqual([f.severity for f in found], ["low"])
        self.assertEqual(found[0].location, "body@1:1")
        self.assertEqual(at_33.exit_code, 0)
        self.assertEqual(at_33.score, 95)
        at_55 = lint_text("Progress check", sentence(55))
        self.assertEqual([f.severity for f in rules(at_55, "sentence-length")], ["low"])
        at_56 = lint_text("Progress check", sentence(56))
        self.assertEqual(
            [f.severity for f in rules(at_56, "sentence-length")], ["medium"]
        )
        self.assertEqual(at_56.exit_code, 1)

    def test_long_sentence_location_and_evidence(self):
        first = "Short opening sentence."
        second = " ".join(["alpha"] * 34) + "."
        report = lint_text("Progress check", first + "\n\n" + second)
        found = rules(report, "sentence-length")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].location, "body@3:1")
        self.assertTrue(found[0].evidence.startswith("alpha alpha alpha"))

    def test_body_metrics_count_latin_words_and_cjk_characters(self):
        report = lint_text("进展同步", "我们提供 API 服务。")
        self.assertEqual(report.metrics["body_words"], 7)
        self.assertEqual(report.metrics["body_sentences"], 1)
        self.assertEqual(report.findings, ())

    def test_url_counts_as_one_token_and_markup_is_not_counted(self):
        report = lint_text(
            "Progress check",
            "Read [our short guide](https://example.com/a/very/long/path?x=1) or https://example.com/b.",
        )
        # Read + our short guide (3) + or + link (raw URL) = 6 tokens; the
        # Markdown destination is markup and adds no token beyond its anchor.
        self.assertEqual(report.metrics["body_words"], 6)
        self.assertEqual(report.metrics["links"], 2)


class ChineseUnicodeTests(unittest.TestCase):
    CLEAN_SUBJECT = "关于缩短新员工上手周期的想法"
    CLEAN_BODY = (
        "你好，梅雅：\n\n"
        "我注意到贵司最近在招聘三位客户成功经理。新同事往往需要数周才能熟悉交接流程。\n\n"
        "我们帮助团队把关键交接整理成共享地图，无需更换现有系统。下周方便用二十分钟聊聊吗？\n\n"
        "祝好，\n林晓"
    )

    def test_clean_chinese_draft_passes_with_100(self):
        report = lint_text(self.CLEAN_SUBJECT, self.CLEAN_BODY)
        self.assertEqual(report.findings, ())
        self.assertEqual(report.score, 100)
        self.assertEqual(report.grade, "A")
        self.assertEqual(report.exit_code, 0)
        self.assertGreater(report.metrics["body_words"], 50)
        self.assertEqual(report.metrics["body_paragraphs"], 4)
        self.assertEqual(report.metrics["questions"], 1)

    def test_emoji_are_not_counted_as_words_and_do_not_crash(self):
        report = lint_text("打个招呼 👋", "你好 👋 我们是团队。")
        self.assertEqual(report.metrics["body_words"], 7)
        self.assertEqual(report.findings, ())
        self.assertEqual(report.score, 100)

    def test_chinese_spam_phrase_and_fullwidth_exclamation(self):
        report = lint_text("通知", "限时优惠，名额有限！！")
        self.assertEqual(
            [(f.severity, f.evidence) for f in rules(report, "spam-phrase")],
            [("medium", "限时优惠")],
        )
        self.assertEqual(
            [f.severity for f in rules(report, "exclamation-run")], ["low"]
        )
        self.assertEqual(report.exit_code, 1)


class ConfigAndScoringTests(unittest.TestCase):
    def test_default_config_round_trips_through_mapping(self):
        default = RuleConfig()
        self.assertEqual(RuleConfig.from_mapping(default.to_mapping()), default)
        self.assertEqual(RuleConfig.from_mapping({}), default)

    def test_subject_threshold_override_changes_severity_and_exit(self):
        cfg = RuleConfig.from_mapping({"subject_low": 10, "subject_high": 20})
        low = lint_text("a" * 15, PERFECT_BODY, config=cfg)
        self.assertEqual([f.severity for f in rules(low, "subject-length")], ["low"])
        self.assertEqual(low.exit_code, 0)
        high = lint_text("a" * 21, PERFECT_BODY, config=cfg)
        self.assertEqual(
            [f.severity for f in rules(high, "subject-length")], ["medium"]
        )
        self.assertEqual(high.exit_code, 1)

    def test_config_can_replace_spam_lists(self):
        cfg = RuleConfig.from_mapping({"spam_low": ["synergy"], "spam_medium": []})
        report = lint_text(
            "Quick note", "This urgent note brings synergy to your team.", config=cfg
        )
        spam = rules(report, "spam-phrase")
        self.assertEqual([(f.severity, f.evidence) for f in spam], [("low", "synergy")])
        self.assertEqual(report.exit_code, 0)

    def test_config_can_customise_cta_categories_and_caps_allow(self):
        cfg = RuleConfig.from_mapping(
            {
                "cta_categories": {"ping": ["ping me"], "call": ["book a call"]},
                "caps_allow": ["ACME", "GLOBEX"],
            }
        )
        report = lint_text(
            "ACME GLOBEX alpha beta", "Ping me or book a call.", config=cfg
        )
        cta = rules(report, "cta-conflict")
        self.assertEqual([f.severity for f in cta], ["low"])
        self.assertEqual(report.metrics["cta_categories"], ["ping", "call"])
        self.assertIn("ping", cta[0].message)
        self.assertEqual(rules(report, "all-caps"), [])
        default = lint_text("ACME GLOBEX alpha beta", "ok go")
        self.assertEqual([f.severity for f in rules(default, "all-caps")], ["medium"])
        allowed = lint_text("ACME GLOBEX alpha beta", "ok go", config=cfg)
        self.assertEqual(rules(allowed, "all-caps"), [])

    def test_every_documented_numeric_threshold_is_accepted(self):
        overrides = {
            "subject_low": 50,
            "subject_high": 70,
            "body_words_low": 100,
            "body_words_high": 200,
            "paragraphs_low": 4,
            "paragraphs_high": 8,
            "sentence_words_low": 20,
            "sentence_words_high": 40,
            "links_low": 1,
            "links_high": 3,
            "excl_low_run": 2,
            "excl_high_run": 4,
            "cta_low": 2,
            "cta_high": 4,
            "questions_low": 2,
            "questions_high": 4,
            "caps_ratio_low": 0.2,
            "caps_ratio_high": 0.6,
            "caps_min_tokens": 3,
        }
        cfg = RuleConfig.from_mapping(overrides)
        self.assertEqual(cfg.subject_high, 70)
        self.assertEqual(cfg.caps_ratio_high, 0.6)
        self.assertEqual(cfg.links_high, 3)

    def test_config_unknown_keys_raise(self):
        with self.assertRaises(ConfigError):
            RuleConfig.from_mapping({"subjet_low": 10})
        with self.assertRaises(ConfigError):
            RuleConfig.from_mapping({"subject_low": 10, "mystery": True})

    def test_config_type_range_and_pair_validation(self):
        bad_payloads = [
            {"subject_low": True},
            {"subject_low": "60"},
            {"subject_low": 1.5},
            {"subject_low": -1},
            {"subject_low": 90, "subject_high": 80},
            {"caps_ratio_low": -0.1},
            {"caps_ratio_high": 1.1},
            {"caps_ratio_low": 0.7, "caps_ratio_high": 0.5},
            {"caps_min_tokens": 0},
            {"excl_low_run": 1, "excl_high_run": 0},
            {"questions_low": 0},
            {"spam_low": "synergy"},
            {"spam_low": [""]},
            {"spam_low": [1]},
            {"caps_allow": "API"},
            {"cta_categories": []},
            {"cta_categories": {"call": "book a call"}},
            {"cta_categories": {"call": [""]}},
            {"cta_categories": {"": ["book a call"]}},
            [],
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(ConfigError):
                    RuleConfig.from_mapping(payload)

    def test_scoring_weights_and_grade_bands(self):
        self.assertEqual(DEDUCTIONS, {"high": 30, "medium": 15, "low": 5, "info": 0})
        one_low = lint_text("a" * 61, PERFECT_BODY)
        self.assertEqual(
            (one_low.score, one_low.grade, one_low.exit_code), (95, "A", 0)
        )
        one_medium = lint_text("Quick note", "Thanks!!!")
        self.assertEqual(
            (one_medium.score, one_medium.grade, one_medium.exit_code), (85, "B", 1)
        )
        two_medium = lint_text("Quick note", "Thanks!!! Act now.")
        self.assertEqual(
            (two_medium.score, two_medium.grade, two_medium.exit_code), (70, "C", 1)
        )
        three_medium = lint_text("Quick note", "Thanks!!! Act now. Buy now.")
        self.assertEqual(three_medium.exit_code, 1)
        self.assertEqual(three_medium.score, 55)
        self.assertEqual(three_medium.grade, "D")
        self.assertGreaterEqual(three_medium.score, 0)

    def test_score_is_clamped_at_zero_for_many_findings(self):
        report = lint_text(
            "Thanks!!! Act now!",
            "!!! Act now. Buy now. Order now. Click here. Cash bonus. Winner. Congratulations.",
        )
        self.assertEqual(report.score, 0)
        self.assertEqual(report.grade, "D")
        self.assertEqual(report.exit_code, 1)

    def test_many_low_findings_can_pass_without_medium(self):
        body = " ".join(f"https://example.com/{i}" for i in range(3))
        report = lint_text("Quick note", body)
        self.assertEqual(report.exit_code, 0)
        self.assertTrue(all(f.severity == "low" for f in report.findings))
        self.assertEqual(report.score, 80)
        self.assertEqual(report.grade, "B")

    def test_library_draft_validation_errors(self):
        cases = [
            ("not a draft", {}),
            ("subject type", {"subject": 123, "body": "ok"}),
            ("body type", {"subject": "ok", "body": None}),
            ("to type", {"subject": "ok", "body": "ok", "to": 5}),
            ("to list item", {"subject": "ok", "body": "ok", "to": ["a@b.com", 3]}),
            ("placeholders type", {"subject": "ok", "body": "ok", "placeholders": "x"}),
            (
                "placeholder key",
                {"subject": "ok", "body": "ok", "placeholders": {"": "x"}},
            ),
            (
                "placeholder value",
                {"subject": "ok", "body": "ok", "placeholders": {"{{a}}": 1}},
            ),
            (
                "placeholder list",
                {"subject": "ok", "body": "ok", "placeholders": ["<X>", ""]},
            ),
            ("sender type", {"subject": "ok", "body": "ok", "sender": []}),
            (
                "sender unknown",
                {"subject": "ok", "body": "ok", "sender": {"from": "x"}},
            ),
            ("sender value", {"subject": "ok", "body": "ok", "sender": {"name": 1}}),
            (
                "compliance type",
                {"subject": "ok", "body": "ok", "check_compliance": "yes"},
            ),
        ]
        for label, kwargs in cases:
            with self.subTest(label=label):
                if kwargs == {}:
                    draft = "not a draft"
                else:
                    draft = Draft(**kwargs)
                with self.assertRaises(DraftError):
                    check_draft(draft)
        self.assertTrue(issubclass(DraftError, ValueError))
        self.assertIsNone(
            validate_draft(Draft(subject="ok", body="ok", to="maya@acme.com"))
        )
        validate_draft(Draft(subject="ok", body="ok", to=["a@b.com", "c@d.com"]))


class ComplianceTests(unittest.TestCase):
    def test_missing_metadata_gives_three_info_reminders_without_changing_exit(self):
        report = lint_text(PERFECT_SUBJECT, PERFECT_BODY, check_compliance=True)
        self.assertEqual(
            [(f.rule, f.severity) for f in report.findings],
            [
                ("sender-identity", "info"),
                ("opt-out", "info"),
                ("postal-address", "info"),
            ],
        )
        self.assertTrue(
            all("非法律意见" in f.advice or "提醒" in f.advice for f in report.findings)
        )
        self.assertEqual(report.score, 100)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.counts["info"], 3)

    def test_complete_metadata_satisfies_all_three(self):
        report = lint_text(
            PERFECT_SUBJECT,
            PERFECT_BODY,
            check_compliance=True,
            sender={
                "name": "Alex Rivera",
                "email": "alex@example.com",
                "address": "100 Market Street, Suite 300, San Francisco, CA",
                "unsubscribe_url": "https://example.com/unsubscribe",
            },
        )
        self.assertEqual(report.findings, ())
        self.assertEqual(report.score, 100)

    def test_partial_metadata_only_reports_remaining_items(self):
        draft = Draft(
            subject=PERFECT_SUBJECT,
            body=PERFECT_BODY + "\n\nYou can opt out at any time.\nAlex",
            sender={"name": "Alex Rivera", "email": "not-an-email"},
            check_compliance=True,
        )
        report = check_draft(draft)
        self.assertEqual(
            [f.rule for f in report.findings if f.category == "compliance"],
            ["sender-identity", "postal-address"],
        )
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.score, 100)

    def test_body_opt_out_cue_and_english_address_satisfy_without_metadata(self):
        body = (
            PERFECT_BODY
            + "\n\nTo unsubscribe, reply stop.\nAcme Inc, 100 Market Street, Suite 300"
        )
        report = lint_text(PERFECT_SUBJECT, body, check_compliance=True)
        self.assertEqual([f.rule for f in report.findings], ["sender-identity"])
        self.assertEqual(report.findings[0].severity, "info")

    def test_chinese_address_and_unsubscribe_cue_are_recognised(self):
        body = "你好，我们是团队。地址：上海市浦东新区世纪大道100号。可随时退订。"
        report = lint_text(
            "进展同步",
            body,
            check_compliance=True,
            sender={"name": "林晓", "email": "lin@example.com"},
        )
        self.assertEqual(report.findings, ())
        self.assertEqual(report.score, 100)
        self.assertEqual(report.exit_code, 0)

    def test_compliance_off_by_default(self):
        self.assertEqual(lint_text(PERFECT_SUBJECT, PERFECT_BODY).findings, ())
        self.assertEqual(
            lint_text(PERFECT_SUBJECT, PERFECT_BODY, check_compliance=False).counts[
                "info"
            ],
            0,
        )


class CommandLineTests(CLITestCase):
    def test_cli_json_clean_draft_exit_0_and_schema(self):
        path = self.draft_file()
        code, out, err = run_cli(path, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        data = json.loads(out)
        self.assertEqual(data["tool"], "coldcheck")
        self.assertEqual(data["version"], "0.1.0")
        self.assertEqual(data["score"], 100)
        self.assertEqual(data["grade"], "A")
        self.assertEqual(data["findings"], [])
        self.assertEqual(data["exit_code"], 0)
        self.assertTrue(data["ok"])
        self.assertIn("metrics", data)
        self.assertIn("advisory", data)
        self.assertNotIn("Traceback", out)

    def test_cli_json_violations_exit_1(self):
        path = self.draft_file(
            body="Hi {{first_name}}, act now if you want the roadmap."
        )
        code, out, err = run_cli(path, "--json")
        self.assertEqual(code, 1, err)
        data = json.loads(out)
        self.assertEqual(data["exit_code"], 1)
        self.assertFalse(data["ok"])
        self.assertLess(data["score"], 100)
        self.assertEqual(data["grade"], "D")
        rule_ids = {f["rule"] for f in data["findings"]}
        self.assertEqual(rule_ids, {"merge-tag", "spam-phrase"})
        self.assertIn("high", {f["severity"] for f in data["findings"]})
        self.assertEqual(
            set(data["findings"][0]),
            {
                "rule",
                "severity",
                "category",
                "location",
                "message",
                "advice",
                "evidence",
            },
        )

    def test_cli_subject_and_body_file_clean_human_output(self):
        body_path = self.write_text("body.txt", PERFECT_BODY)
        code, out, err = run_cli("--subject", PERFECT_SUBJECT, "--body-file", body_path)
        self.assertEqual(code, 0, err)
        self.assertIn("结论：通过", out)
        self.assertIn("未发现问题", out)
        self.assertIn("退出码 0", out)
        self.assertIn("不预测送达率", out)

    def test_cli_body_from_stdin(self):
        code, out, err = run_cli(
            "--subject",
            PERFECT_SUBJECT,
            "--body-file",
            "-",
            "--json",
            stdin_bytes=PERFECT_BODY.encode("utf-8"),
        )
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["score"], 100)
        self.assertEqual(data["metrics"]["body_paragraphs"], 4)

    def test_cli_json_draft_from_stdin(self):
        payload = json.dumps(
            {"subject": PERFECT_SUBJECT, "body": PERFECT_BODY, "to": "maya@acme.com"}
        ).encode("utf-8")
        code, out, err = run_cli("-", "--json", stdin_bytes=payload)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["score"], 100)

    def test_cli_human_violation_lists_id_location_advice_and_evidence(self):
        body_path = self.write_text("body.txt", CLEAN_SHORT_BODY)
        code, out, err = run_cli("--subject", "Thanks!!!", "--body-file", body_path)
        self.assertEqual(code, 1, err)
        self.assertIn("结论：需修改", out)
        self.assertIn("退出码 1", out)
        self.assertIn("[medium] exclamation-run", out)
        self.assertIn("位置：subject@1:7", out)
        self.assertIn("建议：", out)
        self.assertIn("证据：!!!", out)
        self.assertIn("评分 85/100", out)
        self.assertIn("等级 B", out)

    def test_cli_subject_mode_medium_finding_from_rules_override(self):
        body_path = self.write_text("body.txt", PERFECT_BODY)
        rules_path = self.write_json(
            "rules.json", {"subject_low": 10, "subject_high": 20}
        )
        code, out, err = run_cli(
            "--subject",
            "a" * 15,
            "--body-file",
            body_path,
            "--rules",
            rules_path,
            "--json",
        )
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(
            [(f["rule"], f["severity"]) for f in data["findings"]],
            [("subject-length", "low")],
        )
        self.assertEqual(data["score"], 95)
        code, out, err = run_cli(
            "--subject",
            "a" * 21,
            "--body-file",
            body_path,
            "--rules",
            rules_path,
            "--json",
        )
        self.assertEqual(code, 1, err)
        data = json.loads(out)
        self.assertEqual(
            [(f["rule"], f["severity"]) for f in data["findings"]],
            [("subject-length", "medium")],
        )

    def test_cli_rules_errors_exit_2(self):
        path = self.draft_file()
        missing = str(self.tmp / "missing.json")
        invalid = self.write_text("invalid.json", "{not json")
        unknown = self.write_json("unknown.json", {"subjet_low": 10})
        wrong_type = self.write_json("wrong.json", {"subject_low": "ten"})
        bad_pair = self.write_json("pair.json", {"subject_low": 90, "subject_high": 80})
        for rules_path in (missing, invalid, unknown, wrong_type, bad_pair):
            with self.subTest(rules=rules_path):
                code, out, err = run_cli(path, "--rules", rules_path)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("输入错误", err)
                self.assertNotIn("Traceback", err)

    def test_cli_draft_json_input_errors_exit_2(self):
        invalid_json = self.write_text("bad.json", "{")
        array_json = self.write_text("array.json", "[]")
        missing_body = self.write_json("nobody.json", {"subject": "Quick note"})
        missing_subject = self.write_json("nosubject.json", {"body": "Hello there."})
        wrong_body = self.write_json(
            "wrongbody.json", {"subject": "Quick note", "body": ["x"]}
        )
        unknown_field = self.write_json(
            "unknown.json",
            {"subject": "Quick note", "body": "Hello there.", "subjet": "x"},
        )
        bad_compliance = self.write_json(
            "badcomp.json",
            {
                "subject": "Quick note",
                "body": "Hello there.",
                "check_compliance": "true",
            },
        )
        bad_sender = self.write_json(
            "badsender.json",
            {"subject": "Quick note", "body": "Hello there.", "sender": {"from": "x"}},
        )
        bad_placeholder = self.write_json(
            "badph.json",
            {
                "subject": "Quick note",
                "body": "Hello there.",
                "placeholders": {"{{x}}": 1},
            },
        )
        bad_to = self.write_json(
            "badto.json", {"subject": "Quick note", "body": "Hello there.", "to": 5}
        )
        cases = [
            str(self.tmp / "does-not-exist.json"),
            invalid_json,
            array_json,
            missing_body,
            missing_subject,
            wrong_body,
            unknown_field,
            bad_compliance,
            bad_sender,
            bad_placeholder,
            bad_to,
        ]
        for path in cases:
            with self.subTest(path=Path(path).name):
                code, out, err = run_cli(path, "--json")
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("输入错误", err)
                self.assertNotIn("Traceback", err)

    def test_cli_invalid_stdin_json_and_invalid_utf8_exit_2(self):
        code, out, err = run_cli("-", "--json", stdin_bytes=b"{not json")
        self.assertEqual(code, 2)
        self.assertIn("输入错误", err)
        code, out, err = run_cli("-", "--json", stdin_bytes=b"\xff\xfe\xfa")
        self.assertEqual(code, 2)
        self.assertIn("UTF-8", err)

    def test_cli_body_file_and_argument_errors_exit_2(self):
        missing = str(self.tmp / "missing.txt")
        directory = str(self.tmp)
        bad_utf8 = self.write_text("bad.txt", b"\xff\xfe\xfa")
        draft_path = self.draft_file()
        body_path = self.write_text("body.txt", CLEAN_SHORT_BODY)
        cases = [
            ("--subject", "Quick note", "--body-file", missing),
            ("--subject", "Quick note", "--body-file", directory),
            ("--subject", "Quick note", "--body-file", bad_utf8),
            ("--subject", "Quick note"),
            ("--body-file", body_path),
            (draft_path, "--subject", "Quick note", "--body-file", body_path),
            (),
        ]
        for args in cases:
            with self.subTest(args=args):
                code, out, err = run_cli(*args)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertTrue("输入错误" in err or "usage:" in err, err)
                self.assertNotIn("Traceback", err)

    def test_cli_empty_body_from_stdin_is_a_high_finding_not_input_error(self):
        code, out, err = run_cli(
            "--subject", "Quick note", "--body-file", "-", "--json", stdin_bytes=b""
        )
        self.assertEqual(code, 1, err)
        data = json.loads(out)
        self.assertEqual(
            [(f["rule"], f["severity"]) for f in data["findings"]],
            [("empty-body", "high")],
        )

    def test_cli_empty_subject_string_is_a_high_finding(self):
        body_path = self.write_text("body.txt", PERFECT_BODY)
        code, out, err = run_cli("--subject", "", "--body-file", body_path, "--json")
        self.assertEqual(code, 1, err)
        data = json.loads(out)
        self.assertEqual(
            [(f["rule"], f["severity"]) for f in data["findings"]],
            [("empty-subject", "high")],
        )

    def test_cli_compliance_flag_and_json_flag(self):
        path = self.draft_file()
        code, out, err = run_cli(path, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["counts"]["info"], 0)
        code, out, err = run_cli(path, "--json", "--compliance")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["counts"]["info"], 3)
        self.assertEqual(data["score"], 100)
        self.assertEqual(
            [f["rule"] for f in data["findings"]],
            ["sender-identity", "opt-out", "postal-address"],
        )
        flagged = self.draft_file(
            "flagged.json", check_compliance=True, to="maya@acme.com"
        )
        code, out, err = run_cli(flagged, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["counts"]["info"], 3)

    def test_cli_rules_can_clear_spam_lists(self):
        body_path = self.write_text("body.txt", "Act now and win a cash bonus.")
        rules_path = self.write_json("rules.json", {"spam_medium": [], "spam_low": []})
        code, out, err = run_cli(
            "--subject", "Quick note", "--body-file", body_path, "--json"
        )
        self.assertEqual(code, 1, err)
        code, out, err = run_cli(
            "--subject",
            "Quick note",
            "--body-file",
            body_path,
            "--rules",
            rules_path,
            "--json",
        )
        # "win" is not a phrase; "winner" is, so clearing the lists removes all spam hits.
        self.assertEqual(code, 0, err)
        self.assertNotIn(
            "spam-phrase", {f["rule"] for f in json.loads(out)["findings"]}
        )

    def test_cli_version(self):
        code, out, err = run_cli("--version")
        self.assertEqual(code, 0, err)
        self.assertIn("coldcheck 0.1.0", out)

    def test_cli_main_is_callable_in_process(self):
        body_path = self.write_text("body.txt", CLEAN_SHORT_BODY)
        out, err = io.StringIO(), io.StringIO()
        code = cli_main(
            ["--subject", "Thanks!!!", "--body-file", body_path, "--json"],
            stdin=io.StringIO(""),
            stdout=out,
            stderr=err,
        )
        self.assertEqual(code, 1)
        self.assertEqual(err.getvalue(), "")
        data = json.loads(out.getvalue())
        self.assertEqual(data["findings"][0]["rule"], "exclamation-run")
        self.assertEqual(data["exit_code"], 1)
        out, err = io.StringIO(), io.StringIO()
        code = cli_main(
            ["--body-file", body_path], stdin=io.StringIO(""), stdout=out, stderr=err
        )
        self.assertEqual(code, 2)
        self.assertIn("输入错误", err.getvalue())


if __name__ == "__main__":
    unittest.main()
