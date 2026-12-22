# Force-loss tracker (see README): Neon import webhook -> alerts, /unplayed -> report
import base64, json, os, re, time, urllib.request, urllib.error
E = os.environ
D = "https://discord.com/api/v10"
N = "https://neonsportz.com/api/leagues/" + E["NEON_LEAGUE"]
WARN, FLAG = int(E["WARN_AT"]), int(E["FLAG_AT"])
_c = {}


def aws(name):
    if name not in _c:
        import boto3
        _c[name] = boto3.client(name)
    return _c[name]


def tok():
    if "tok" not in _c:
        _c["tok"] = aws("ssm").get_parameter(Name=E["TOKEN_PARAM"], WithDecryption=True)["Parameter"]["Value"]
    return _c["tok"]


def http(url, m="GET", body=None, bot=False):
    h = {"User-Agent": "DiscordBot (nc2-unplayed, 1)", "Content-Type": "application/json"}
    if bot:
        h["Authorization"] = "Bot " + tok()
    req = urllib.request.Request(url, method=m, headers=h, data=None if body is None else json.dumps(body).encode())
    for _ in range(4):
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                b = r.read()
                return json.loads(b) if b else None
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise RuntimeError(f"{m} {url.split('?')[0]} -> HTTP {e.code}")
            time.sleep(float(e.headers.get("Retry-After") or 2))
    raise RuntimeError(f"{url} rate limited")


def count(games):
    # Force loss: the opponent was given the FW. Fair sims don't count. Owned teams only.
    c = {}
    for g in games:
        if g["status"] == 1 or g["stageIndex"] != 1 or g["weekIndex"] > 17:
            continue
        t = g["awayTeam"] if g["home_fw"] else g["homeTeam"] if g["away_fw"] else None
        m = (t or {}).get("leaguemember")
        if m:
            u = m["user"]
            r = c.setdefault(t["abbrName"], {"team": t["displayName"], "owner": u["username"],
                                             "id": u["discord_id"], "fl": 0})
            r["fl"] += 1
    return c


def tally():
    lg = http(N + "/")
    url = f"{N}/games/?size=100&stageIndex=1&seasonIndex={lg['season']}"
    games = []
    while url:
        j = http(url)
        games += j["results"]
        url = j.get("next")
    return lg["season"], lg.get("calendar_year"), count(games)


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
    season, year, c = tally()
    p = E["STATE_PARAM"]
    try:
        seen = set(json.loads(aws("ssm").get_parameter(Name=p)["Parameter"]["Value"]))
    except aws("ssm").exceptions.ParameterNotFound:
        seen = set()
    todo = due(season, c, seen)
    if todo:
        want = {norm(x) for x in E["ALERT_ROLES"].split(",")}
        ids = [r["id"] for r in http(f"{D}/guilds/{E['GUILD_ID']}/roles", bot=True) if norm(r["name"]) in want]
        text = " ".join(f"<@&{i}>" for i in ids) + f"\n**Force losses, {year} regular season** (warn {WARN}, boot at {FLAG})\n"
        http(f"{D}/channels/{E['COMMISH_CHANNEL_ID']}/messages", "POST",
             {"content": text + "\n".join(line(*t) for t in todo), "allowed_mentions": {"roles": ids}}, bot=True)
        for lv, ab, r in todo:
            seen |= {f"{season}:{ab}:{r['id']}:{x}" for x in (WARN, FLAG) if x <= lv}
        keep = sorted(k for k in seen if k.startswith(f"{season}:"))
        aws("ssm").put_parameter(Name=p, Value=json.dumps(keep), Type="String", Overwrite=True)
        if len(ids) < len(want):
            raise RuntimeError(f"Posted, but found only {len(ids)} of the roles {E['ALERT_ROLES']}")
    print(json.dumps({"season": season, "alerts": [t[1] for t in todo]}))


def handler(ev, ctx):
    ev = ev or {}
    if "requestContext" in ev:  # Neon webhook: unsigned, so it only triggers a fresh read of Neon
        b = ev.get("body") or "{}"
        if json.loads(base64.b64decode(b) if ev.get("isBase64Encoded") else b).get("event") == "league_import_completed":
            aws("lambda").invoke(FunctionName=ctx.function_name, InvocationType="Event", Payload=b'{}')
        return {"statusCode": 202, "body": "ok"}
    if ev.get("action") != "report":
        return check()
    season, year, c = tally()
    rows = sorted(c.items(), key=lambda x: -x[1]["fl"])
    body = "\n".join(f"`{r['fl']:>2}` **{ab}** {r['owner']}" for ab, r in rows)
    http(f"{D}/webhooks/{E['APP_ID']}/{ev['interaction_token']}/messages/@original", "PATCH",
         {"content": f"**Force losses, {year} regular season** (warn {WARN}, boot at {FLAG})\n" + (body or "None yet."),
          "allowed_mentions": {"parse": []}})
