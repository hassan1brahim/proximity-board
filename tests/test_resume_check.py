from __future__ import annotations

import unittest

from scripts.resume_check import (HYPHEN_BREAK_RE, bullet_layout_errors, ResumeCheckError, _text_above_skills, lint_source,
                                  parse_gaps, parse_keywords, skills_block_errors)


def kw_block(count: int, evidence: str = "Project A") -> str:
    return "\n".join(f"% KW-{i:02d}: phrase {i} | {evidence}" for i in range(1, count + 1))


class ParseKeywordsTest(unittest.TestCase):
    def test_accepts_six_to_twelve_with_evidence(self):
        for count in (6, 12):
            self.assertEqual(len(parse_keywords(kw_block(count))), count)

    def test_rejects_too_few_or_too_many(self):
        for count in (5, 13, 15):
            with self.assertRaises(ResumeCheckError):
                parse_keywords(kw_block(count))

    def test_rejects_missing_evidence(self):
        source = kw_block(5) + "\n% KW-06: React"
        with self.assertRaisesRegex(ResumeCheckError, "names no evidence"):
            parse_keywords(source)

    def test_rejects_gap_in_numbering_and_duplicates(self):
        with self.assertRaises(ResumeCheckError):
            parse_keywords(kw_block(6).replace("KW-03", "KW-09"))
        with self.assertRaises(ResumeCheckError):
            parse_keywords(kw_block(6).replace("phrase 2", "phrase 1"))

    def test_gaps_are_reported(self):
        self.assertEqual(parse_gaps("% GAP: Kubernetes\n% GAP: Go"), ("Kubernetes", "Go"))


class LintSourceTest(unittest.TestCase):
    def test_flags_skills_keyword_dump(self):
        body = r"\textbf{Role-aligned evidence:} problem-solving; final presentation"
        self.assertTrue(lint_source(body))

    def test_flags_bolded_keyword_inside_bullet(self):
        self.assertTrue(lint_source(r"\item Shipped \textbf{React} features."))

    def test_allows_bolded_figures_inside_bullet(self):
        source = r"\item Cut latency \textbf{87\%} with \textbf{zero data loss}."
        self.assertEqual(lint_source(source), [])

    def test_allows_bold_headings_and_comments(self):
        source = kw_block(6) + "\n% ATS KEYWORDS USED\n" + r"\textbf{Languages:} Python" + "\n" + r"\item Shipped React features."
        self.assertEqual(lint_source(source), [])


class ResumeStyleRulesTest(unittest.TestCase):
    def test_flags_niche_jargon_in_bullets(self):
        self.assertTrue(lint_source(r"\item Fine-tuned DistilBERT to \textbf{98\%} precision."))
        self.assertTrue(lint_source(r"\item Compared TF-IDF and KNN baselines on \textbf{1,560} tickets."))

    def test_flags_raw_counts_and_before_after_pairs(self):
        for bullet in (r"\item Restored \textbf{141 tests} on every change.",
                       r"\item Matched the gauge on \textbf{6 of 6} images.",
                       r"\item Doubled throughput \textbf{from 4 to 8} tickets per session."):
            self.assertTrue(lint_source(bullet), bullet)

    def test_allows_percentages_and_people(self):
        self.assertEqual(lint_source(r"\item Cut latency \textbf{87\%} for \textbf{890 students}."), [])

    def test_flags_wrapped_and_short_bullets(self):
        def word(x0, y, x1, text):
            return f'<word xMin="{x0}" yMin="{y}" xMax="{x1}" yMax="{y + 9}">{text}</word>'
        bbox = "\n".join([
            word(28.8, 60, 88, "Education"),
            word(29, 100, 37, "\u2022"), word(41.8, 100, 570, "full"),
            word(29, 120, 37, "\u2022"), word(41.8, 120, 300, "short"),
            word(41.8, 132, 200, "wrapped"),
            word(28.8, 150, 120, "Technical"), word(124, 150, 170, "Skills"),
        ])
        errors = bullet_layout_errors(bbox, 612)
        self.assertEqual(len(errors), 2)
        self.assertIn("fills only", errors[0])
        self.assertIn("wraps", errors[1])


class HardcodedSkillsTest(unittest.TestCase):
    canonical = "\\section{Technical Skills}\n\\textbf{Languages:} Python, Java, C\n"

    def test_accepts_the_canonical_block_verbatim(self):
        resume = r"\item Shipped React features." + "\n" + self.canonical + "\n\\end{document}\n"
        self.assertEqual(skills_block_errors(resume, self.canonical), [])

    def test_rejects_a_tailored_skills_block(self):
        tailored = self.canonical.replace("Python, ", "Python, Spark, ", 1)
        self.assertTrue(skills_block_errors(tailored + "\n\\end{document}\n", self.canonical))


class HyphenBreakTest(unittest.TestCase):
    def test_detects_word_split_across_lines(self):
        self.assertEqual(HYPHEN_BREAK_RE.findall("in React, Type-\n   Script and"), [("Type", "Script")])

    def test_ignores_real_hyphenated_words_on_one_line(self):
        self.assertEqual(HYPHEN_BREAK_RE.findall("an open-source, 21-file reskin"), [])


class TextAboveSkillsTest(unittest.TestCase):
    def test_cuts_at_skills_heading(self):
        text = "Experience\n  Built React apps\nTechnical Skills\n  Kubernetes\n"
        above = _text_above_skills(text)
        self.assertIn("React", above)
        self.assertNotIn("Kubernetes", above)

    def test_requires_skills_heading(self):
        with self.assertRaises(ResumeCheckError):
            _text_above_skills("Experience\nBuilt things\n")


if __name__ == "__main__":
    unittest.main()
