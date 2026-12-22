# /rules worker: reads #league-rules live, answers by section or keyword (see README)
import json, os, re
from nc2discord import request, edit_reply
E = os.environ
LIMIT = 1990
CFG = json.loads(E["RULES_CONFIG"])  # src/rules_config.json


def heading(line):
    t = re.sub(r"[^A-Za-z0-9 &/']", "", line).strip()
    letters = [c for c in t if c.isalpha()]
    if not letters or len(t) > 40 or sum(c.isupper() for c in letters) < 0.8 * len(letters):
        return None
    return " ".join(w.capitalize() for w in t.split())


def sections(text):
    # headless chunks join the previous section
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


def answer(text, q=None, chan="0"):
    secs, q = sections(text), (q or "").strip().lower()
    if not q:
        return f"📝 Rules: <#{chan}>. Sections: " + ", ".join(n for n, _ in secs) + "."
    k = CFG["aliases"].get(q, q)
    for name, body in secs:
        if k == name.lower() or (len(k) > 2 and name.lower().startswith(k)):
            return fit(f"📝 **League Rules: {name}**\n{body}", chan)
    words = [w for w in re.findall(r"[a-z0-9]+", q) if w not in CFG["stop"]] or q.split()
    hits = [(sum(w in ln.lower() for w in words), n, ln.strip()) for n, b in secs for ln in b.splitlines()]
    best = max((h[0] for h in hits), default=0)
    if not best:
        return f"No rule mentions **{q}**."
    groups = {}
    for score, name, line in hits:
        if score == best and line:
            groups.setdefault(name, []).append(line)
    body = "\n\n".join(f"**{n}**\n" + "\n".join(ls) for n, ls in groups.items())
    return fit(f"📝 **Rules matching \"{q}\"**\n\n{body}", chan)


def rules_text(chan):
    # Pinned messages first, so a long announcement posted later can't replace the rules
    try:
        pins = request("GET", f"/channels/{chan}/messages/pins") or {}
    except RuntimeError:  # pins endpoint unavailable: fall back to recent messages
        pins = {}
    for msgs in ([i["message"] for i in pins.get("items", [])], None):
        msgs = msgs if msgs is not None else request("GET", f"/channels/{chan}/messages?limit=50") or []
        best = max((m.get("content") or "" for m in msgs), key=len, default="")
        if len(best) >= 200:
            return best
    raise RuntimeError("Can't read rules: check Message Content Intent + Read Message History")


def handler(ev, ctx):
    ev, chan = ev or {}, E["RULES_CHANNEL_ID"]
    itok, err = ev.get("interaction_token"), None
    try:
        text = answer(rules_text(chan), ev.get("query"), chan)
    except Exception as e:
        err = e
        text = "Couldn't read the rules right now; a commish was alerted."
    print(json.dumps({"user": ev.get("user"), "query": ev.get("query"), "error": str(err) if err else None}))
    if itok:
        edit_reply(itok, {"content": text, "allowed_mentions": {"parse": []}})
    if err:
        raise err
    return {"text": text}
