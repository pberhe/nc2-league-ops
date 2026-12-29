import email.message, io, json, pathlib, sys, unittest, urllib.error
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src/layer/python"))  # the nc2discord layer
import nc2discord


def http_error(code, body=b"", headers=None):
    h = email.message.Message()
    for k, v in (headers or {}).items():
        h[k] = v
    return urllib.error.HTTPError("https://x", code, "err", h, io.BytesIO(body))


class RequestTests(unittest.TestCase):
    def call(self, *responses, **kw):
        with mock.patch("urllib.request.urlopen", side_effect=responses) as self.urlopen, \
             mock.patch("time.sleep") as self.sleep:
            return nc2discord.request("GET", "https://x/y", bot=False, **kw)

    def test_429_waits_as_long_as_discord_asks_then_retries(self):
        limited = http_error(429, json.dumps({"retry_after": 2}).encode())
        self.assertEqual(self.call(limited, io.BytesIO(b'{"ok": true}')), {"ok": True})
        self.sleep.assert_called_once_with(2.25)

    def test_429_without_json_uses_the_retry_after_header(self):
        self.call(http_error(429, b"<html>", {"Retry-After": "3"}), io.BytesIO(b""))
        self.sleep.assert_called_once_with(3.25)

    def test_gives_up_after_the_last_try(self):
        with self.assertRaisesRegex(RuntimeError, "rate limited 2 times"):
            self.call(*[http_error(429, b'{"retry_after": 1}') for _ in range(2)], tries=2)

    def test_other_errors_are_not_retried(self):
        with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
            self.call(http_error(403, b"Missing Access"))
        self.assertEqual(self.urlopen.call_count, 1)


if __name__ == "__main__":
    unittest.main()
