"""Shared by every NC2 Lambda (deployed as the nc2-discord layer): bot token + one HTTP helper."""
import json, os, time, urllib.request, urllib.error

API = "https://discord.com/api/v10"
_token = None


def token():
    global _token
    if _token is None:
        import boto3  # in the Lambda runtime; tests never reach this
        _token = boto3.client("ssm").get_parameter(Name=os.environ["TOKEN_PARAM"],
                                                   WithDecryption=True)["Parameter"]["Value"]
    return _token


def request(method, url, body=None, bot=True, headers=None, tries=5):
    """JSON over HTTPS. Paths starting with / go to Discord. Waits out 429s as long as the server asks."""
    url = API + url if url.startswith("/") else url
    h = {"User-Agent": "DiscordBot (nc2-league-ops, 1)", "Content-Type": "application/json", **(headers or {})}
    if bot:
        h["Authorization"] = "Bot " + token()
    data = None if body is None else json.dumps(body).encode()
    for _ in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, h, method=method), timeout=15) as r:
                b = r.read()
                return json.loads(b) if b else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            if e.code != 429:
                raise RuntimeError(f"{method} {url.split('?')[0]} -> HTTP {e.code}: {raw[:200]!r}")
            try:
                wait = float(json.loads(raw).get("retry_after"))
            except (ValueError, TypeError, AttributeError):
                wait = float(e.headers.get("Retry-After") or 1)
            time.sleep(wait + 0.25)
    raise RuntimeError(f"{method} {url.split('?')[0]} rate limited {tries} times")


def edit_reply(interaction_token, body):
    """Replace the deferred 'thinking...' reply of a slash command."""
    request("PATCH", f"/webhooks/{os.environ['APP_ID']}/{interaction_token}/messages/@original", body)
