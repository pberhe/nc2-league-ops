import importlib.util, os, pathlib, unittest

ROOT = pathlib.Path(__file__).parent.parent
os.environ.update(NEON_LEAGUE="NC3", WARN_AT="6", FLAG_AT="8")
spec = importlib.util.spec_from_file_location("unplayed", ROOT / "src/unplayed/index.py")
up = importlib.util.module_from_spec(spec)
spec.loader.exec_module(up)


def team(abbr, owner=None):
    t = {"abbrName": abbr, "displayName": abbr.title(), "leaguemember": None}
    if owner:
        t["leaguemember"] = {"user": {"username": owner, "discord_id": owner + "-id"}}
    return t


def game(home, away, week=3, stage=1, status=2, simmed=False, home_fw=False, away_fw=False):
    # Field names and meanings as returned by Neon's /api/leagues/{abbrev}/games/
    return {"homeTeam": home, "awayTeam": away, "weekIndex": week, "stageIndex": stage, "status": status,
            "simmed": simmed, "home_fw": home_fw, "away_fw": away_fw}


NYJ, SEA, CPU = team("NYJ", "jets"), team("SEA", "shark"), team("CHI")


class CountTests(unittest.TestCase):
    def test_force_win_counts_against_the_team_that_did_not_get_it(self):
        c = up.count([game(SEA, NYJ, home_fw=True), game(SEA, NYJ, away_fw=True)])
        self.assertEqual((c["NYJ"]["fw"], c["SEA"]["fw"]), (1, 1))

    def test_fair_sim_counts_for_both_owners(self):
        c = up.count([game(SEA, NYJ, simmed=True)])
        self.assertEqual((c["NYJ"]["sim"], c["SEA"]["sim"]), (1, 1))

    def test_played_games_do_not_count(self):
        self.assertEqual(up.count([game(SEA, NYJ)]), {})

    def test_cpu_teams_are_skipped(self):
        c = up.count([game(CPU, NYJ, simmed=True)])
        self.assertEqual(list(c), ["NYJ"])

    def test_preseason_playoffs_and_unplayed_status_are_excluded(self):
        c = up.count([game(SEA, NYJ, stage=0, simmed=True),     # preseason
                      game(SEA, NYJ, week=18, simmed=True),     # wild card (playoffs)
                      game(SEA, NYJ, status=1, simmed=True)])   # not played yet
        self.assertEqual(c, {})

    def test_last_regular_season_week_counts(self):
        self.assertIn("NYJ", up.count([game(SEA, NYJ, week=17, home_fw=True)]))


class DueTests(unittest.TestCase):
    def rows(self, n):
        return {"NYJ": {"team": "Jets", "owner": "jets", "id": "jets-id", "fw": n, "sim": 0}}

    def test_below_warn_is_quiet(self):
        self.assertEqual(up.due(2, self.rows(5), set()), [])

    def test_warn_then_flag_once_each(self):
        self.assertEqual([t[0] for t in up.due(2, self.rows(6), set())], [6])
        self.assertEqual(up.due(2, self.rows(7), {"2:NYJ:jets-id:6"}), [])
        self.assertEqual([t[0] for t in up.due(2, self.rows(8), {"2:NYJ:jets-id:6"})], [8])

    def test_jumping_past_both_posts_only_the_limit(self):
        self.assertEqual([t[0] for t in up.due(2, self.rows(9), set())], [8])

    def test_new_owner_or_new_season_alerts_again(self):
        self.assertEqual(len(up.due(3, self.rows(6), {"2:NYJ:jets-id:6"})), 1)
        r = self.rows(6)
        r["NYJ"]["id"] = "new-owner-id"
        self.assertEqual(len(up.due(2, r, {"2:NYJ:jets-id:6"})), 1)


class RoleNameTests(unittest.TestCase):
    def test_role_names_match_loosely(self):
        self.assertEqual(up.norm("Commish"), up.norm("commishes"))
        self.assertEqual(up.norm("co commishes"), up.norm("Co-Commish"))
        self.assertNotEqual(up.norm("Commish"), up.norm("co commishes"))


if __name__ == "__main__":
    unittest.main()
