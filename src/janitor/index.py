import json, os, time, urllib.request, urllib.error, boto3
API = "https://discord.com/api/v10"
E = os.environ
_tok = None


def tok():
    global _tok
    if _tok is None:
        _tok = boto3.client("ssm").get_parameter(Name=E["TOKEN_PARAM"], WithDecryption=True)["Parameter"]["Value"]
    return _tok


def call(m, p, body=None):
    for _ in range(5):
        h = {"Authorization": "Bot " + tok(), "User-Agent": "DiscordBot (nc2-janitor, 1.1)",
             "X-Audit-Log-Reason": "NC2 Janitor", "Content-Type": "application/json"}
        req = urllib.request.Request(API + p, method=m, headers=h, data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                b = r.read()
                return json.loads(b) if b else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            if e.code == 429:
                time.sleep(float(json.loads(raw or b"{}").get("retry_after", 1)) + 0.25)
                continue
            raise RuntimeError(f"{m} {p} -> HTTP {e.code}: {raw[:200]!r}")
    raise RuntimeError(f"{m} {p} rate limited")


CMD = [{"name": "clear-archive", "description": "Delete last week's game channels from Game Archive (run before importing)",
        "default_member_permissions": "16",
        "options": [{"type": 3, "name": "mode", "description": "Delete (default) removes the channels; Preview only lists them",
                     "choices": [{"name": "Delete", "value": "delete"}, {"name": "Preview", "value": "preview"}]}]}]


def cleanup(dry):
    g = E["GUILD_ID"]
    cn = E.get("ARCHIVE_CATEGORY", "Game Archive").lower()
    chans = call("GET", f"/guilds/{g}/channels")
    cats = [c for c in chans if c["type"] == 4 and c["name"].strip().lower() == cn]
    if len(cats) != 1:
        raise RuntimeError(f"Expected 1 '{cn}' category, found {len(cats)}")
    t = sorted([c for c in chans if c.get("parent_id") == cats[0]["id"]], key=lambda c: c.get("position", 0))
    out = {"found": len(t), "channels": [c["name"] for c in t], "dry_run": dry, "deleted": [], "failed": []}
    if dry:
        return out
    if len(t) > int(E.get("MAX_DELETES", "40")):
        raise RuntimeError(f"Safety stop: {len(t)} channels is over MAX_DELETES")
    for c in t:
        try:
            call("DELETE", f"/channels/{c['id']}")
            out["deleted"].append(c["name"])
        except Exception as e:
            out["failed"].append(f"{c['name']}: {e}")
    return out


def msg(o):
    ls = "\n".join("- " + n for n in o["channels"][:40])
    if o["dry_run"]:
        s = f"**Preview:** {o['found']} channel(s) in Game Archive would be deleted.\n{ls}"
        return s + ("\nRun `/clear-archive` to delete them." if o["found"] else "\nNothing to clean. Go ahead and import.")
    s = f"**Deleted {len(o['deleted'])} of {o['found']}** Game Archive channel(s)."
    if o["failed"]:
        return s + "\nFailed:\n" + "\n".join(o["failed"])[:1500]
    return s + "\nArchive is clear. Press Import in Neon."


def handler(ev, ctx):
    ev = ev or {}
    if ev.get("action") == "register":
        return call("PUT", f"/applications/{E['APP_ID']}/guilds/{E['GUILD_ID']}/commands", CMD)
    itok = ev.get("interaction_token")
    try:
        o = cleanup(ev.get("dry_run", True))
        text, err = msg(o), bool(o["failed"])
    except Exception as e:
        o, text, err = {"error": str(e)}, f"Janitor error: {e}"[:1900], True
    print(json.dumps({"user": ev.get("user"), **o, "deleted_count": len(o.get("deleted", [])), "failed_count": len(o.get("failed", []))}))
    if itok:
        call("PATCH", f"/webhooks/{E['APP_ID']}/{itok}/messages/@original", {"content": text[:1990]})
    if err:
        raise RuntimeError(text)
    return o
