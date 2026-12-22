import importlib.util, pathlib, unittest

spec = importlib.util.spec_from_file_location("rules", pathlib.Path(__file__).parent.parent / "src/rules/index.py")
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
    def test_topic(self):
        out = rules.answer(SAMPLE, topic="scheduling", chan="1")
        self.assertTrue(out.startswith("\U0001F4DD **League Rules: Scheduling**"))
        self.assertIn("12 Hour Rule", out)
        self.assertNotIn("No CPU trades", out)

    def test_topic_4th_and_general(self):
        self.assertIn("Must punt", rules.answer(SAMPLE, topic="4th"))
        self.assertIn("All-Madden", rules.answer(SAMPLE, topic="general"))

    def test_search_all_words_case_insensitive(self):
        out = rules.answer(SAMPLE, search="fw NOTICE")
        self.assertIn("Agreed Time Rule", out)
        self.assertNotIn("12 Hour Rule", out)

    def test_search_no_match(self):
        self.assertIn("No rule mentions", rules.answer(SAMPLE, search="kickoff"))

    def test_no_args_lists_sections(self):
        out = rules.answer(SAMPLE, chan="99")
        self.assertIn("<#99>", out)
        self.assertIn("Trading", out)

    def test_long_output_is_trimmed_under_discord_limit(self):
        big = SAMPLE + "\n---\n\nGAMEPLAY RULES\n" + "\n".join(f"Rule line {i} about the clock" for i in range(400))
        out = rules.answer(big, topic="gameplay", chan="7")
        self.assertLessEqual(len(out), rules.LIMIT)
        self.assertTrue(out.endswith("full rules in <#7>"))


if __name__ == "__main__":
    unittest.main()
