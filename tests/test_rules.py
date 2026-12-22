import importlib.util, os, pathlib, sys, unittest

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "src/layer/python"))  # the nc2discord layer
os.environ["RULES_CONFIG"] = (ROOT / "src/rules_config.json").read_text()

spec = importlib.util.spec_from_file_location("rules", ROOT / "src/rules/index.py")
rules = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rules)

# Same shape as the real #league-rules message (headings, '---' separators, emoji, a headless Penalty chunk).
SAMPLE = """MADDEN SIM LEAGUE RULES

 Mode: All-Madden | Sim
 Advance: 48 hrs from last advance

---

\U0001F91D TRADING

 No CPU trades
 3 Commish approvals required

---

\U0001F4C5 SCHEDULING

 12 Hour Rule: Respond to opponent within 12 hours or else FW
 Agreed Time Rule: No-shows = FW unless proper notice given

---

\U0001F501 POSITION CHANGES

 ALLOWED:
OL \u2194 OL
CB \u2194 S is not allowed

---

 Penalty: 1-game suspension or dev trait removed

---

 4TH DOWN RULES

Own 45 or deeper: Must punt
Down more than 9 points: go for it
"""


class SectionTests(unittest.TestCase):
    def test_sections_and_names(self):
        names = [n for n, _ in rules.sections(SAMPLE)]
        self.assertEqual(names, ["General", "Trading", "Scheduling", "Position Changes", "4th Down Rules"])

    def test_headless_chunk_joins_previous_section(self):
        body = dict(rules.sections(SAMPLE))["Position Changes"]
        self.assertIn("Penalty: 1-game suspension", body)

    def test_heading_detection(self):
        self.assertEqual(rules.heading("\U0001F91D TRADING"), "Trading")
        self.assertIsNone(rules.heading(" Mode: All-Madden | Sim"))


class AnswerTests(unittest.TestCase):
    def test_section_name_shows_whole_section(self):
        out = rules.answer(SAMPLE, "Scheduling", chan="1")
        self.assertTrue(out.startswith("\U0001F4DD **League Rules: Scheduling**"))
        self.assertIn("12 Hour Rule", out)
        self.assertNotIn("No CPU trades", out)

    def test_section_prefix_and_aliases(self):
        self.assertIn("Must punt", rules.answer(SAMPLE, "4th down"))
        self.assertIn("League Rules: Position Changes", rules.answer(SAMPLE, "position"))
        self.assertIn("League Rules: Trading", rules.answer(SAMPLE, "trades"))
        self.assertIn("League Rules: Scheduling", rules.answer(SAMPLE, "fw"))
        self.assertIn("All-Madden", rules.answer(SAMPLE, "general"))

    def test_search_all_words(self):
        out = rules.answer(SAMPLE, "fw NOTICE")
        self.assertIn("Agreed Time Rule", out)
        self.assertNotIn("12 Hour Rule", out)

    def test_question_ignores_filler_words(self):
        out = rules.answer(SAMPLE, "can I move a CB to S?")
        self.assertIn("CB \u2194 S", out)

    def test_falls_back_to_best_partial_match(self):
        out = rules.answer(SAMPLE, "punt kickoff")
        self.assertIn("Must punt", out)

    def test_no_match(self):
        self.assertIn("No rule mentions", rules.answer(SAMPLE, "kickoff"))

    def test_empty_lists_sections(self):
        out = rules.answer(SAMPLE, "", chan="99")
        self.assertIn("<#99>", out)
        self.assertIn("Trading", out)

    def test_long_output_is_trimmed_under_discord_limit(self):
        big = SAMPLE + "\n---\n\nGAMEPLAY RULES\n" + "\n".join(f"Rule line {i} about the clock" for i in range(400))
        out = rules.answer(big, "gameplay", chan="7")
        self.assertLessEqual(len(out), rules.LIMIT)
        self.assertTrue(out.endswith("full rules in <#7>"))


if __name__ == "__main__":
    unittest.main()
