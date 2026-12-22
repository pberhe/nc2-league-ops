# /rules worker (see README)
import json, os, re, time, urllib.request, urllib.error
API = "https://discord.com/api/v10"
E = os.environ
LIMIT = 1990
_tok = None

def tok():
    global _tok
    if _tok is None:
        import boto3
        _tok = boto3.client("ssm").get_parameter(Name=E["TOKEN_PARAM"], WithDecryption=True)["Parameter"]["Value"]
    return _tok

def call(m, p, body=None):
    req = urllib.request.Request(API + p, method=m, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bot " + tok(), "Content-Type": "application/json",
                                          "User-Agent": "DiscordBot (nc2-rules, 1)"})
    for _ in range(3):
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                b = r.read()
                return json.loads(b) if b else None
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise RuntimeError(f"{m} {p} -> HTTP {e.code}: {e.read()[:200]!r}")
            time.sleep(2)
    raise RuntimeError(f"{m} {p} rate limited")

def heading(line):
    t = re.sub(r"[^A-Za-z0-9 &/']", "", line).strip()
    letters = [c for c in t if c.isalpha()]
    if not letters or len(t) > 40 or sum(c.isupper() for c in letters) < 0.8 * len(letters):
        return None
    return " ".join(w.capitalize() for w in t.split())

def sections(text):
    # headless chunks (e.g. Penalty) join the previous section
    out = []
    for i, chunk in enumerate(c.strip() for c in re.split(r"(?m)^\s*-{3,}\s*$", text)):
        if not chunk:
            continue
        first, _, rest = chunk.partition("\n")
        h = heading(first)
        if i == 0:
            out.append(("General", rest.strip() if h else chunk))
        elif h:
            out.append((h, rest.strip()))
        elif out:
            out[-1] = (out[-1][0], out[-1][1] + "\n\n" + chunk)
    return out

def fit(text, chan):
    if len(text) <= LIMIT:
        return text
    more = f"\n... full rules in <#{chan}>"
    return text[:LIMIT - len(more)].rsplit("\n", 1)[0] + more

def answer(text, topic=None, search=None, chan="0"):
    secs = sections(text)
    if search:
        words = search.lower().split()
        hits = {}
        for name, body in secs:
            for line in body.splitlines():
                if line.strip() and all(w in line.lower() for w in words):
                    hits.setdefault(name, []).append(line.strip())
        if not hits:
            return f"No rule mentions **{search}**."
        parts = [f"**{n}**\n" + "\n".join(ls) for n, ls in hits.items()]
        return fit(f"\U0001F4DD **Rules matching \"{search}\"**\n\n" + "\n\n".join(parts), chan)
    if topic:
        for name, body in secs:
            if topic.lower() in name.lower():
                return fit(f"\U0001F4DD **League Rules: {name}**\n{body}", chan)
        return f"No **{topic}** section in <#{chan}>."
    return f"\U0001F4DD Rules: <#{chan}>. Sections: " + ", ".join(n for n, _ in secs) + ". Use `topic:` or `search:`."

def rules_text(chan):
    msgs = call("GET", f"/channels/{chan}/messages?limit=50") or []
    best = max((m.get("content") or "" for m in msgs), key=len, default="")
    if len(best) < 200:
        raise RuntimeError("Can't read rules: check Message Content Intent + Read Message History")
    return best

def handler(ev, ctx):
    ev, chan = ev or {}, E["RULES_CHANNEL_ID"]
    itok, err = ev.get("interaction_token"), None
    try:
        text = answer(rules_text(chan), ev.get("topic"), ev.get("search"), chan)
    except Exception as e:
        err = e
        text = "Couldn't read the rules right now; a commish was alerted."
    print(json.dumps({"user": ev.get("user"), "topic": ev.get("topic"), "search": ev.get("search"),
                      "error": str(err) if err else None}))
    if itok:
        call("PATCH", f"/webhooks/{E['APP_ID']}/{itok}/messages/@original",
             {"content": text, "allowed_mentions": {"parse": []}})
    if err:
        raise err
    return {"text": text}
