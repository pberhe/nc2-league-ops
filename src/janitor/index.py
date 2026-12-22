import json, os
from nc2discord import request, edit_reply
E = os.environ

CMD = json.loads(E["COMMANDS"])  # every slash command, from src/commands.json


def cleanup(dry):
    g = E["GUILD_ID"]
    cn = E.get("ARCHIVE_CATEGORY", "Game Archive").lower()
    chans = request("GET", f"/guilds/{g}/channels")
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
            request("DELETE", f"/channels/{c['id']}", headers={"X-Audit-Log-Reason": "NC2 Janitor"})
            out["deleted"].append(c["name"])
        except Exception as e:
            if "HTTP 404" in str(e):  # already gone, e.g. a second /clear-archive at the same time
                out["deleted"].append(c["name"])
            else:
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
        return request("PUT", f"/applications/{E['APP_ID']}/guilds/{E['GUILD_ID']}/commands", CMD)
    itok = ev.get("interaction_token")
    try:
        o = cleanup(ev.get("dry_run", True))
        text, err = msg(o), bool(o["failed"])
    except Exception as e:
        o, text, err = {"error": str(e)}, f"Janitor error: {e}"[:1900], True
    print(json.dumps({"user": ev.get("user"), **o, "deleted_count": len(o.get("deleted", [])), "failed_count": len(o.get("failed", []))}))
    if itok:
        edit_reply(itok, {"content": text[:1990]})
    if err:
        raise RuntimeError(text)
    return o
