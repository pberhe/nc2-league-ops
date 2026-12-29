# Force-loss tracker (see README): Neon import webhook -> alerts, /unplayed -> report
import base64, json, os, re
from nc2discord import request, edit_reply
E = os.environ
N = "https://neonsportz.com/api/leagues/" + E["NEON_LEAGUE"]
WARN, FLAG = int(E["WARN_AT"]), int(E["FLAG_AT"])
_c = {}


def aws(name):
    if name not in _c:
        import boto3
        _c[name] = boto3.client(name)
    return _c[name]


def count(games, since=None):
    # Force loss: the opponent was given the FW. Fair sims don't count. Owned teams only.
    # since: {team: first week of its current owner}; earlier games belonged to someone else.
    c, since = {}, since or {}
    for g in games:
        if g["status"] == 1 or g["stageIndex"] != 1 or g["weekIndex"] > 17:
            continue
        t = g["awayTeam"] if g["home_fw"] else g["homeTeam"] if g["away_fw"] else None
        m = (t or {}).get("leaguemember")
        if m and g["weekIndex"] >= since.get(t["abbrName"], 0):
            u = m["user"]
            r = c.setdefault(t["abbrName"], {"team": t["displayName"], "owner": u["username"],
                                             "id": u["discord_id"], "fl": 0})
            r["fl"] += 1
    return c


def pages(url):
    out = []
    while url:
        j = request("GET", url, bot=False)
        out += j["results"]
        url = j.get("next")
    return out


def load_state():
    try:
        st = json.loads(aws("ssm").get_parameter(Name=E["STATE_PARAM"])["Parameter"]["Value"])
    except aws("ssm").exceptions.ParameterNotFound:
        st = {}
    return st if isinstance(st, dict) else {"alerted": st}  # older format: just the alert keys


def track_owners(owners, season, week, now):
    # owners: {team: {"id", "season", "week"}}; now: {team: current owner's Discord id}.
    # A new owner starts at the current week; the same owner in a new season starts at 0 (the beginning).
    changed = False
    for ab, uid in now.items():
        rec = owners.get(ab)
        if rec is None or rec["season"] != season or rec["id"] != uid:
            start = week if rec and rec["id"] != uid else 0
            owners[ab], changed = {"id": uid, "season": season, "week": start}, True
    return changed


def tally(st):
    lg = request("GET", N + "/", bot=False)
    season = lg["season"]
    now = {t["abbrName"]: t["leaguemember"]["user"]["discord_id"]
           for t in pages(f"{N}/teams/?size=100") if t.get("leaguemember")}
    owners = st.setdefault("owners", {})
    # Preseason: the whole season is ahead (0). After the season: it is all behind (18, past the last week).
    week = {0: 0, 1: lg["week"]}.get(lg["stage"], 18)
    # Offseason changes aren't saved: preseason records them, so a new owner's next season counts from week 1.
    changed = track_owners(owners, season, week, now) and lg["stage"] in (0, 1)
    games = pages(f"{N}/games/?size=100&stageIndex=1&seasonIndex={season}")
    return season, lg.get("calendar_year"), count(games, {ab: r["week"] for ab, r in owners.items()}), changed


def due(season, c, seen):
    # [(level, abbr, row)] for owners newly at WARN or FLAG; only the higher level if both are new
    out = []
    for ab, r in sorted(c.items()):
        n = r["fl"]
        new = [lv for lv in (WARN, FLAG) if n >= lv and f"{season}:{ab}:{r['id']}:{lv}" not in seen]
        if new:
            out.append((max(new), ab, r))
    return out


def line(lv, ab, r):
    tag = "\U0001F6A8 reached the limit (boot)" if lv == FLAG else "\u26A0\uFE0F heads-up"
    return f"{tag}: **{r['team']}** ({r['owner']}): {r['fl']} force losses"


def norm(s):
    return re.sub(r"(es|s)$", "", re.sub(r"[^a-z]", "", s.lower()))


def check():
    st = load_state()
    season, year, c, changed = tally(st)
    seen = set(st.get("alerted", []))
    todo = due(season, c, seen)
    if todo:
        want = {norm(x) for x in E["ALERT_ROLES"].split(",")}
        ids = [r["id"] for r in request("GET", f"/guilds/{E['GUILD_ID']}/roles") if norm(r["name"]) in want]
        text = " ".join(f"<@&{i}>" for i in ids) + f"\n**Force losses, {year} regular season** (warn {WARN}, boot at {FLAG})\n"
        request("POST", f"/channels/{E['COMMISH_CHANNEL_ID']}/messages",
                {"content": text + "\n".join(line(*t) for t in todo), "allowed_mentions": {"roles": ids}})
        for lv, ab, r in todo:
            seen |= {f"{season}:{ab}:{r['id']}:{x}" for x in (WARN, FLAG) if x <= lv}
    if todo or changed:
        st["alerted"] = sorted(k for k in seen if k.startswith(f"{season}:"))
        # shortcut: one standard SSM parameter holds 4 KB (~32 teams of state fits), use DynamoDB if it grows
        aws("ssm").put_parameter(Name=E["STATE_PARAM"], Value=json.dumps(st), Type="String", Overwrite=True)
    if todo and len(ids) < len(want):
        raise RuntimeError(f"Posted, but found only {len(ids)} of the roles {E['ALERT_ROLES']}")
    print(json.dumps({"season": season, "alerts": [t[1] for t in todo]}))


def webhook(ev, ctx):
    # Neon doesn't sign webhooks, so a call only triggers a fresh read of Neon. Anything else gets 400
    # (no crash, no alert email, and Neon doesn't retry 4xx).
    try:
        b = ev.get("body") or ""
        event = json.loads(base64.b64decode(b) if ev.get("isBase64Encoded") else b).get("event")
    except (ValueError, TypeError, AttributeError):
        event = None
    headers = {k.lower(): v for k, v in (ev.get("headers") or {}).items()}
    if event != "league_import_completed" or "x-neonsportz-event" not in headers:
        return {"statusCode": 400, "body": "not a NeonSportz import event"}
    aws("lambda").invoke(FunctionName=ctx.function_name, InvocationType="Event", Payload=b"{}")
    return {"statusCode": 202, "body": "ok"}


def handler(ev, ctx):
    ev = ev or {}
    if "requestContext" in ev:
        return webhook(ev, ctx)
    if ev.get("action") != "report":
        return check()
    try:
        st = load_state()
        season, year, c, _ = tally(st)  # owner changes are only saved by check(), after an import
        rows = sorted(c.items(), key=lambda x: -x[1]["fl"])
        body = "\n".join(f"`{r['fl']:>2}` **{ab}** {r['owner']}" for ab, r in rows)
        text = f"**Force losses, {year} regular season** (warn {WARN}, boot at {FLAG})\n" + (body or "None yet.")
    except Exception:
        edit_reply(ev["interaction_token"], {"content": "Couldn't reach Neon right now. Try again in a few minutes."})
        raise  # still counts as an error, so the alarm fires
    edit_reply(ev["interaction_token"], {"content": text, "allowed_mentions": {"parse": []}})
