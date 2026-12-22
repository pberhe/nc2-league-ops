"""Hourly config canary: catches the failures where Discord never reaches us.

Checks, using the bot token, that Discord would still deliver /clear-archive:
endpoint URL and public key match this stack, the command is registered,
and exactly one archive category is visible. Raises on any problem so the
Lambda Errors metric (and the nc2-canary-failed alarm) sees it.
"""
import json, os, urllib.request, boto3
API = "https://discord.com/api/v10"
E = os.environ
_tok = None


def tok():
    global _tok
    if _tok is None:
        _tok = boto3.client("ssm").get_parameter(Name=E["TOKEN_PARAM"], WithDecryption=True)["Parameter"]["Value"]
    return _tok


def get(p):
    req = urllib.request.Request(API + p, headers={
        "Authorization": "Bot " + tok(), "User-Agent": "DiscordBot (nc2-canary, 1.0)"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def handler(ev, ctx):
    g, problems = E["GUILD_ID"], []
    app = get("/applications/@me")
    url = (app.get("interactions_endpoint_url") or "").rstrip("/")
    if url != E["ENDPOINT_URL"].rstrip("/"):
        problems.append(f"Interactions Endpoint URL is '{url or 'unset'}', expected the stack's InteractionsUrl")
    if app.get("verify_key") != E["PUBLIC_KEY"]:
        problems.append("Discord public key no longer matches PublicKey; every request will get a 401")
    cmds = [c["name"] for c in get(f"/applications/{E['APP_ID']}/guilds/{g}/commands")]
    for want in ("clear-archive", "rules", "unplayed"):
        if want not in cmds:
            problems.append(f"/{want} is not registered in the server (found {cmds})")
    cn = E.get("ARCHIVE_CATEGORY", "Game Archive").lower()
    cats = [c for c in get(f"/guilds/{g}/channels") if c["type"] == 4 and c["name"].strip().lower() == cn]
    if len(cats) != 1:
        problems.append(f"Expected 1 '{cn}' category visible to the bot, found {len(cats)}")
    print(json.dumps({"ok": not problems, "problems": problems}))
    if problems:
        raise RuntimeError("; ".join(problems))
    return {"ok": True}
