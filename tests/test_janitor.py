import importlib.util, os, pathlib, sys, unittest

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "src/layer/python"))  # the nc2discord layer
os.environ.update(COMMANDS="[]", GUILD_ID="g", ARCHIVE_CATEGORY="Game Archive", MAX_DELETES="40")
spec = importlib.util.spec_from_file_location("janitor", ROOT / "src/janitor/index.py")
jan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jan)


def cat(id_, name):
    return {"id": id_, "type": 4, "name": name}


def chan(id_, parent, name=None):
    return {"id": id_, "type": 0, "parent_id": parent, "name": name or f"ch-{id_}", "position": int(id_)}


class FakeDiscord:
    """Stands in for nc2discord.request: serves a channel list, records deletes."""
    def __init__(self, channels, gone=()):
        self.channels, self.deleted, self.gone = channels, [], set(gone)

    def __call__(self, method, url, body=None, **kw):
        if method == "GET":
            return self.channels
        cid = url.rsplit("/", 1)[1]
        if cid in self.gone:
            raise RuntimeError(f"DELETE /channels/{cid} -> HTTP 404: Unknown Channel")
        self.deleted.append(cid)


class CleanupTests(unittest.TestCase):
    def run_cleanup(self, channels, dry=False):
        fake = FakeDiscord(channels)
        jan.request = fake
        return jan.cleanup(dry), fake

    def test_deletes_only_channels_inside_game_archive(self):
        chans = [cat("100", "Game Archive"), cat("200", "[NC3] Week 5 Games"),
                 chan("1", "100"), chan("2", "100"), chan("3", "200"), chan("4", None)]
        out, fake = self.run_cleanup(chans)
        self.assertEqual(sorted(fake.deleted), ["1", "2"])
        self.assertEqual(out["failed"], [])

    def test_category_name_match_ignores_case_and_spaces(self):
        out, fake = self.run_cleanup([cat("100", " game archive "), chan("1", "100")])
        self.assertEqual(fake.deleted, ["1"])

    def test_preview_deletes_nothing(self):
        out, fake = self.run_cleanup([cat("100", "Game Archive"), chan("1", "100")], dry=True)
        self.assertEqual((out["found"], fake.deleted), (1, []))

    def test_two_archive_categories_stop_the_run(self):
        with self.assertRaisesRegex(RuntimeError, "found 2"):
            self.run_cleanup([cat("100", "Game Archive"), cat("101", "Game Archive"), chan("1", "100")])

    def test_missing_archive_category_stops_the_run(self):
        with self.assertRaisesRegex(RuntimeError, "found 0"):
            self.run_cleanup([cat("200", "Weekly Games"), chan("1", "200")])

    def test_channel_already_deleted_is_not_a_failure(self):
        jan.request = FakeDiscord([cat("100", "Game Archive"), chan("1", "100"), chan("2", "100")], gone={"1"})
        out = jan.cleanup(False)
        self.assertEqual((out["failed"], len(out["deleted"])), ([], 2))

    def test_more_than_max_deletes_stops_before_deleting(self):
        chans = [cat("100", "Game Archive")] + [chan(str(i), "100") for i in range(1, 42)]
        with self.assertRaisesRegex(RuntimeError, "Safety stop"):
            out, fake = self.run_cleanup(chans)
        self.assertEqual(jan.request.deleted, [])


if __name__ == "__main__":
    unittest.main()
