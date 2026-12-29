import importlib.util, json, os, pathlib, sys, unittest

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "src/layer/python"))  # the nc2discord layer
os.environ.update(NEON_LEAGUE="NC3", WARN_AT="6", FLAG_AT="8", STATE_PARAM="/state",
                  ALERT_ROLES="Commish,co commishes", GUILD_ID="g", COMMISH_CHANNEL_ID="cc", APP_ID="app")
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
    def test_force_win_is_a_force_loss_for_the_other_team(self):
        c = up.count([game(SEA, NYJ, home_fw=True), game(SEA, NYJ, home_fw=True), game(SEA, NYJ, away_fw=True)])
        self.assertEqual((c["NYJ"]["fl"], c["SEA"]["fl"]), (2, 1))

    def test_fair_sims_do_not_count(self):
        self.assertEqual(up.count([game(SEA, NYJ, simmed=True)]), {})

    def test_played_games_do_not_count(self):
        self.assertEqual(up.count([game(SEA, NYJ)]), {})

    def test_cpu_teams_are_skipped(self):
        self.assertEqual(up.count([game(NYJ, CPU, home_fw=True)]), {})

    def test_preseason_playoffs_and_unplayed_status_are_excluded(self):
        c = up.count([game(SEA, NYJ, stage=0, home_fw=True),     # preseason
                      game(SEA, NYJ, week=18, home_fw=True),     # wild card (playoffs)
                      game(SEA, NYJ, status=1, home_fw=True)])   # not played yet
        self.assertEqual(c, {})

    def test_last_regular_season_week_counts(self):
        self.assertIn("NYJ", up.count([game(SEA, NYJ, week=17, home_fw=True)]))


class DueTests(unittest.TestCase):
    def rows(self, n):
        return {"NYJ": {"team": "Jets", "owner": "jets", "id": "jets-id", "fl": n}}

    def test_below_warn_is_quiet(self):
        self.assertEqual(up.due(2, self.rows(5), set()), [])

    def test_warn_then_boot_once_each(self):
        self.assertEqual([t[0] for t in up.due(2, self.rows(6), set())], [6])
        self.assertEqual(up.due(2, self.rows(7), {"2:NYJ:jets-id:6"}), [])
        self.assertEqual([t[0] for t in up.due(2, self.rows(8), {"2:NYJ:jets-id:6"})], [8])

    def test_jumping_past_both_posts_only_the_boot_alert(self):
        self.assertEqual([t[0] for t in up.due(2, self.rows(9), set())], [8])

    def test_new_owner_or_new_season_alerts_again(self):
        self.assertEqual(len(up.due(3, self.rows(6), {"2:NYJ:jets-id:6"})), 1)
        r = self.rows(6)
        r["NYJ"]["id"] = "new-owner-id"
        self.assertEqual(len(up.due(2, r, {"2:NYJ:jets-id:6"})), 1)

    def test_alert_line(self):
        self.assertIn("8 force losses", up.line(8, "NYJ", self.rows(8)["NYJ"]))
        self.assertIn("boot", up.line(8, "NYJ", self.rows(8)["NYJ"]))


class Ctx:
    function_name = "nc2-unplayed"


class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.invoked = []
        up._c["lambda"] = type("L", (), {"invoke": lambda _, **kw: self.invoked.append(kw)})()

    def call(self, body, headers=None, b64=False):
        return up.handler({"requestContext": {}, "body": body, "isBase64Encoded": b64,
                           "headers": headers if headers is not None else {"X-NeonSportz-Event": "league_import_completed"}}, Ctx())

    def test_neon_import_event_starts_a_check(self):
        self.assertEqual(self.call('{"event": "league_import_completed"}')["statusCode"], 202)
        self.assertEqual(len(self.invoked), 1)

    def test_junk_gets_400_without_crashing_or_checking(self):
        for body in ("not json", "[]", "", '{"event": "other"}', "\x00"):
            self.assertEqual(self.call(body)["statusCode"], 400, body)
        self.assertEqual(self.call('{"event": "league_import_completed"}', headers={})["statusCode"], 400)
        self.assertEqual(self.invoked, [])

    def test_base64_body(self):
        import base64
        b = base64.b64encode(b'{"event": "league_import_completed"}').decode()
        self.assertEqual(self.call(b, b64=True)["statusCode"], 202)


class FakeSSM:
    class exceptions:
        class ParameterNotFound(Exception):
            pass

    def __init__(self):
        self.value = None

    def get_parameter(self, Name):
        if self.value is None:
            raise self.exceptions.ParameterNotFound()
        return {"Parameter": {"Value": self.value}}

    def put_parameter(self, Name, Value, **kw):
        self.value = Value


class FakeWorld:
    """Neon + Discord as nc2discord.request sees them."""
    def __init__(self, games, teams, week=6, stage=1):
        self.games, self.teams, self.week, self.stage, self.posts = games, teams, week, stage, []

    def __call__(self, method, url, body=None, **kw):
        if url == up.N + "/":
            return {"season": 2, "stage": self.stage, "week": self.week, "calendar_year": 2028}
        if url.startswith(up.N + "/teams/"):
            return {"results": self.teams, "next": None}
        if url.startswith(up.N + "/games/"):
            return {"results": self.games, "next": None}
        if url.endswith("/roles"):
            return [{"id": "r1", "name": "Commish"}, {"id": "r2", "name": "Co Commishes"}, {"id": "r3", "name": "Members"}]
        if method == "POST":
            return self.posts.append(body)
        raise AssertionError(f"unexpected {method} {url}")


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.ssm = FakeSSM()
        up._c["ssm"] = self.ssm

    def run_check(self, games, teams, week=6, stage=1):
        world = FakeWorld(games, teams, week, stage)
        up.request = world
        up.check()
        return world

    def six_losses(self, loser, weeks=range(6)):
        return [game(SEA, loser, week=w, home_fw=True) for w in weeks]

    def test_alerts_once_then_stays_quiet(self):
        first = self.run_check(self.six_losses(NYJ), [NYJ, SEA])
        self.assertEqual(len(first.posts), 1)
        self.assertIn("<@&r1> <@&r2>", first.posts[0]["content"])
        self.assertEqual(first.posts[0]["allowed_mentions"], {"roles": ["r1", "r2"]})
        again = self.run_check(self.six_losses(NYJ), [NYJ, SEA])
        self.assertEqual(again.posts, [])

    def test_new_owner_starts_from_zero(self):
        self.run_check(self.six_losses(NYJ, range(5)), [NYJ, SEA], week=5)  # 5 losses, old owner on record
        new_jets = team("NYJ", "newguy")
        later = [game(SEA, new_jets, week=w, home_fw=True) for w in range(6)]  # Neon shows the new owner on all games
        world = self.run_check(later, [new_jets, SEA], week=6)
        self.assertEqual(world.posts, [])  # weeks 0-5 were before he took over, so he has 0
        self.assertEqual(json.loads(self.ssm.value)["owners"]["NYJ"], {"id": "newguy-id", "season": 2, "week": 6})

    def test_owner_change_in_preseason_counts_the_whole_regular_season(self):
        self.run_check([], [NYJ, SEA], week=0, stage=0)
        new_jets = team("NYJ", "newguy")
        self.run_check([], [new_jets, SEA], week=2, stage=0)  # preseason week 3
        self.assertEqual(json.loads(self.ssm.value)["owners"]["NYJ"]["week"], 0)
        later = [game(SEA, new_jets, week=w, home_fw=True) for w in range(6)]
        self.assertEqual(len(self.run_check(later, [new_jets, SEA], week=6).posts), 1)

    def test_offseason_takeover_does_not_inherit_the_old_owners_losses(self):
        self.run_check(self.six_losses(NYJ, range(5)), [NYJ, SEA], week=17)
        new_jets = team("NYJ", "newguy")
        games = [game(SEA, new_jets, week=w, home_fw=True) for w in range(8)]
        self.assertEqual(self.run_check(games, [new_jets, SEA], week=1, stage=2).posts, [])  # Neon still on the old season

    def test_offseason_takeover_still_counts_the_next_season(self):
        # Even if Neon moves to the new season (2) while it still shows the offseason
        self.ssm.value = json.dumps({"owners": {"NYJ": {"id": "jets-id", "season": 1, "week": 0}}})
        new_jets = team("NYJ", "newguy")
        self.run_check([], [new_jets, SEA], week=1, stage=2)
        self.run_check([], [new_jets, SEA], week=0, stage=0)
        games = [game(SEA, new_jets, week=w, home_fw=True) for w in range(6)]
        self.assertEqual(len(self.run_check(games, [new_jets, SEA], week=6).posts), 1)

    def test_owner_last_seen_in_an_older_season_is_replaced_midseason(self):
        self.ssm.value = json.dumps({"owners": {"NYJ": {"id": "jets-id", "season": 1, "week": 0}}})
        new_jets = team("NYJ", "newguy")
        games = [game(SEA, new_jets, week=w, home_fw=True) for w in range(6)]
        self.assertEqual(self.run_check(games, [new_jets, SEA], week=8).posts, [])

    def test_same_owner_in_a_new_season_counts_from_week_1(self):
        self.ssm.value = json.dumps({"owners": {"NYJ": {"id": "jets-id", "season": 1, "week": 9}}})
        self.assertEqual(len(self.run_check(self.six_losses(NYJ), [NYJ, SEA], week=6).posts), 1)

    def test_reads_old_state_format(self):
        self.ssm.value = json.dumps(["2:NYJ:jets-id:6"])
        self.assertEqual(self.run_check(self.six_losses(NYJ), [NYJ, SEA]).posts, [])


class ReportTests(unittest.TestCase):
    def test_neon_down_still_replies_and_raises(self):
        up._c["ssm"] = FakeSSM()
        replies = []
        up.edit_reply = lambda tok, body: replies.append(body)

        def broken(method, url, **kw):
            raise RuntimeError("GET neon -> HTTP 503")
        up.request = broken
        with self.assertRaises(RuntimeError):
            up.handler({"action": "report", "interaction_token": "t"}, None)
        self.assertIn("Couldn't reach Neon", replies[0]["content"])


class RoleNameTests(unittest.TestCase):
    def test_role_names_match_loosely(self):
        self.assertEqual(up.norm("Commish"), up.norm("commishes"))
        self.assertEqual(up.norm("co commishes"), up.norm("Co-Commish"))
        self.assertNotEqual(up.norm("Commish"), up.norm("co commishes"))


if __name__ == "__main__":
    unittest.main()
