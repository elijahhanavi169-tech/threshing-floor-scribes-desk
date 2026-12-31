"""Web UI: stdlib http server + single HTML page. Dark/gold.
Run: python3 app.py  ->  http://localhost:8765"""
import base64, hashlib, hmac, json, os, re, secrets, time
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from memory import open_memory
from agents import Forger, ScriptureChecker, MemoryKeeper
from seed import seed

# ---- Apologetics Community Profile ("Apologists Assemble") ----
# Member records live in the same external memory store as visits
# (Meko when MEKO_API_KEY is set), so profiles survive Render redeploys.
# Passwords are stored only as salted PBKDF2 hashes, never plaintext,
# and member records are never exposed through /api/state or /api/members.
FOUNDER = {"name": "Elijah", "subtitle": "(Eliyahu Hanavi)",
           "office": "Prophet",
           "location": "Denver, Colorado",
           "bio": "Street preaching and doctrine assessments. Tower Index founder. "
                  "Debating sacred-name, Hebrew Israelite, and counter-missionary rhetoric.",
           "lanes": ["Sacred Names", "Hebrew Israelites", "Counter-Missionary",
                     "Defending Apostle Paul"],
           "founder": True}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# ---- Language filter ----
# Every fill-out area that stands in public (signup, profile, verses,
# classes, Roundtable topics and replies) is checked server-side so
# foul language never lands on the site; people say it clean or not
# at all. Biblical words (hell, damn, ass, bastard, whore, cock) are
# Scripture's own vocabulary and pass. The forge input is quoted
# material being assessed and the Ask question is private, so those
# two are deliberately not blocked. The matched word is never echoed
# back and rejected content is never stored.
LANGUAGE_ERROR = "That language doesn't stand here. Say it clean and post again."
_BLOCKED_WORDS = {
    "fuck", "fucks", "fucked", "fucker", "fuckers", "fucking",
    "motherfucker", "motherfuckers", "motherfucking", "fuk", "phuck",
    "shit", "shits", "shitty", "shitting", "bullshit", "shithead",
    "shyt", "bitch", "bitches", "bitching", "biatch", "cunt", "cunts",
    "pussy", "asshole", "assholes", "azzhole", "dickhead", "fuckhead",
    "dumbass", "jackass", "smartass", "badass", "goddamn", "goddammit",
    "goddamned", "piss", "pissed", "pissing", "douche", "douchebag",
    "prick", "wanker", "bollocks", "arsehole", "slut", "sluts",
    "nigger", "niggers", "nigga", "niggas", "faggot", "faggots",
    "fag", "fags", "retard", "retards", "retarded", "spic", "spics",
    "wetback", "wetbacks", "chink", "chinks", "gook", "gooks",
    "kike", "kikes", "tranny", "trannies", "beaner", "beaners",
    "coon", "coons", "dyke", "dykes", "homo", "homos",
}
# Clear roots for the normalized (evasion) pass only.
_BLOCKED_ROOTS = ("motherfuck", "fuck", "shit", "bitch", "cunt",
                  "asshole", "nigger", "nigga", "faggot", "goddamn",
                  "dickhead", "bullshit", "pussy")
_LEET = str.maketrans({"@": "a", "0": "o", "1": "i", "3": "e",
                       "4": "a", "5": "s", "7": "t", "$": "s",
                       "!": "i", "+": "t"})

def _collapse(word):
    return re.sub(r"(.)\1+", r"\1", word)

_COLLAPSED_BLOCKED = {_collapse(w) for w in _BLOCKED_WORDS}
_COLLAPSED_ROOTS = tuple(_collapse(r) for r in _BLOCKED_ROOTS)

def _token_blocked(token):
    """One whitespace token, checked for plain and evaded profanity."""
    low = token.lower()
    # Whole-word pass (Scunthorpe-safe): letters/digits only, exact.
    plain = re.sub(r"[^a-z0-9]", "", low)
    if plain in _BLOCKED_WORDS:
        return True
    # Evasion pass: leet substitutions, punctuation stripped inside
    # the token (f.u.c.k), repeated letters collapsed (fuuuck).
    norm = re.sub(r"[^a-z]", "", low.translate(_LEET))
    if norm:
        collapsed = _collapse(norm)
        if collapsed in _COLLAPSED_BLOCKED:
            return True
        # A clear root with a suffix stuck on (fucking, shithole):
        # only when the token starts with the root, so innocent words
        # merely containing those letters never trip it.
        if any(collapsed.startswith(r) and len(collapsed) > len(r)
               for r in _COLLAPSED_ROOTS):
            return True
    # Masked pass: f*ck, sh*t — star stands for the missing letter.
    if "*" in low:
        masked = re.sub(r"[^a-z*]", "", low.translate(_LEET))
        if masked and set(masked) != {"*"}:
            pattern = "^" + re.escape(masked).replace(r"\*", "[a-z]") + "$"
            if any(re.match(pattern, w) for w in _BLOCKED_WORDS):
                return True
    return False

def _language_error(*values):
    """Plain error when any submitted text carries blocked language."""
    texts = []
    def collect(value):
        if value is None:
            return
        if isinstance(value, (list, tuple)):
            for v in value:
                collect(v)
        elif isinstance(value, dict):
            for v in value.values():
                collect(v)
        else:
            texts.append(str(value))
    for value in values:
        collect(value)
    for text in texts:
        tokens = text.split()
        if any(_token_blocked(t) for t in tokens):
            return LANGUAGE_ERROR
        # Spaced-out evasion: f u c k / fu ck — join runs of short
        # tokens and check the joined word the same way.
        run = ""
        for token in tokens + [""]:
            piece = re.sub(r"[^a-z]", "", token.lower().translate(_LEET))
            if piece and len(piece) <= 3:
                run += piece
                if len(run) >= 4 and _token_blocked(run):
                    return LANGUAGE_ERROR
            else:
                run = ""
    return None

def _hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                 bytes.fromhex(salt), 200_000).hex()
    return salt, digest

def _load_members(mem):
    members = []
    records = []
    try:
        records = mem.search("member", kind="member", limit=500)
    except Exception:
        records = []
    if not records:
        try:
            records = [r for r in mem.all_memories() if r.get("kind") == "member"]
        except Exception:
            records = []
    for r in records:
        try:
            m = json.loads(r["text"])
            if isinstance(m, dict) and m.get("email"):
                members.append(m)
        except Exception:
            pass
    # Dedupe by email, newest record wins.
    by_email = {}
    for m in members:
        key = m["email"].lower()
        old = by_email.get(key)
        if old is None or float(m.get("ts") or 0) >= float(old.get("ts") or 0):
            by_email[key] = m
    return list(by_email.values())

ACCENT_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

def _clean_verses(value):
    """Return (verses, None) or (None, plain error). One to three verses."""
    if value is None:
        return [], None
    if not isinstance(value, list):
        return None, "Verses go up one to three at a time."
    if len(value) > 3:
        return None, "One to three verses on the desk. Take one down first."
    verses = []
    for v in value:
        if not isinstance(v, dict):
            return None, "Each verse needs its reference and its words."
        ref = str(v.get("ref", "")).strip()[:80]
        text = str(v.get("text", "")).strip()[:700]
        if not ref and not text:
            continue
        if not ref or not text:
            return None, "Each verse needs its reference and its words."
        verses.append({"ref": ref, "text": text})
    return verses, None

def _stored_verses(m):
    verses, _ = _clean_verses(m.get("verses") or [])
    return verses or []

# ---- Classes on profiles ----
# A member (the founder the same way) can make a class from their own
# profile; it stands on their profile page for everybody who checks it,
# and the owner can remove it whenever it has run its course. Classes
# ride on the member/founder record like verses and pictures.
MAX_CLASSES = 12

def _stored_classes(m):
    """Sanitized class list from a stored record, oldest first."""
    raw = m.get("classes") if isinstance(m, dict) else None
    if not isinstance(raw, list):
        return []
    classes = []
    for c in raw:
        if not isinstance(c, dict):
            continue
        title = str(c.get("title", "")).strip()[:120]
        if not title:
            continue
        classes.append({
            "id": str(c.get("id", "")).strip()[:40],
            "title": title,
            "description": str(c.get("description", "")).strip()[:1000],
            "when": str(c.get("when", "")).strip()[:120],
            "created": float(c.get("created") or 0),
        })
    return classes[:MAX_CLASSES]

def _public_member(m, detail=False):
    out = {"name": m.get("name", ""), "office": m.get("office", ""),
           "location": m.get("location", ""), "bio": m.get("bio", ""),
           "lanes": m.get("lanes", []), "founder": bool(m.get("founder")),
           "verses": _stored_verses(m), "classes": _stored_classes(m)}
    since = float(m.get("joined") or m.get("ts") or 0)
    if since:
        out["member_since"] = since
    if m.get("picture"):
        out["picture"] = m["picture"]
    if m.get("subtitle"):
        out["subtitle"] = m["subtitle"]
    theme = m.get("theme") if isinstance(m.get("theme"), dict) else {}
    accent = str(theme.get("accent", "")).strip()
    if ACCENT_RE.match(accent):
        out["accent"] = accent.lower()
    # Background image rides only on the profile detail response, so the
    # directory and board stay light. Stored now, ready for wider use.
    if detail and theme.get("background"):
        out["background"] = theme["background"]
    return out

def _verify_member(mem, email, password):
    """Return the member record when email+password match, else None."""
    email = str(email or "").strip().lower()
    password = str(password or "")
    if not email or not password:
        return None
    for m in _load_members(mem):
        if m["email"].lower() == email:
            _, digest = _hash_password(password, m.get("salt", ""))
            if hmac.compare_digest(digest, m.get("hash", "")):
                return m
            return None
    return None

# ---- Founder door ----
# Elijah's own way in. The founder email comes from the FOUNDER_EMAIL
# environment variable (default below); the founder password is set once
# through /api/founder/setup and stored only as a salted PBKDF2 hash in
# the same external store, under kind "founder". It is never logged,
# never returned, and founder records are filtered out of /api/state.
def _founder_email():
    return (os.environ.get("FOUNDER_EMAIL")
            or "elijahhanavi169@gmail.com").strip().lower()

def _load_founder(mem):
    records = []
    try:
        records = mem.search("founder", kind="founder", limit=50)
    except Exception:
        records = []
    if not records:
        try:
            records = [r for r in mem.all_memories()
                       if r.get("kind") == "founder"]
        except Exception:
            records = []
    founder = None
    for r in records:
        try:
            f = json.loads(r["text"])
        except Exception:
            continue
        if isinstance(f, dict) and f.get("email") and f.get("hash"):
            if (founder is None or float(f.get("ts") or 0)
                    >= float(founder.get("ts") or 0)):
                founder = f
    return founder

def _verify_founder(mem, email, password):
    """True when email is the founder email and the password matches."""
    email = str(email or "").strip().lower()
    password = str(password or "")
    if not email or not password or email != _founder_email():
        return False
    f = _load_founder(mem)
    if not f or f.get("email", "").lower() != email:
        return False
    _, digest = _hash_password(password, f.get("salt", ""))
    return hmac.compare_digest(digest, f.get("hash", ""))

def _verify_poster(mem, email, password):
    """Return {name, founder} for a valid founder or member, else None."""
    if _verify_founder(mem, email, password):
        return {"name": FOUNDER["name"], "founder": True}
    member = _verify_member(mem, email, password)
    if member is not None:
        return {"name": member.get("name", ""), "founder": False}
    return None

def _founder_merged(f):
    out = dict(FOUNDER)
    if f:
        for key in ("office", "location", "bio", "lanes", "verses",
                    "classes", "theme", "picture", "joined"):
            if f.get(key) not in (None, "", []):
                out[key] = f[key]
        if not out.get("joined") and f.get("ts"):
            out["joined"] = f["ts"]
    # Read-time rename: a stored founder record may still carry the old
    # lane wording, which would override the seed above.
    if isinstance(out.get("lanes"), list):
        out["lanes"] = ["Defending Apostle Paul"
                        if str(lane).strip() == "Defending Paul" else lane
                        for lane in out["lanes"]]
    return out

def _founder_public(mem=None, detail=False):
    f = _load_founder(mem) if mem is not None else None
    return _public_member(_founder_merged(f), detail=detail)

# ---- Profile pictures ----
# A member's chosen picture rides on their member record (the founder's
# on the founder record) as a small data URL in the same external store,
# so it survives redeploys. The page shrinks phone photos to 512px JPEG
# before sending; the cap below keeps records small enough for the store
# and for the directory/board responses that carry the picture.
PICTURE_RE = re.compile(
    r"^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/]+={0,2})$")
MAX_PICTURE_BYTES = 400 * 1024
PICTURE_MAGIC = {"jpeg": (b"\xff\xd8\xff",),
                 "png": (b"\x89PNG\r\n\x1a\n",)}

def _validate_picture(value):
    """Return (data_url, None) or (None, plain error message)."""
    value = str(value or "").strip()
    m = PICTURE_RE.match(value)
    if not m:
        return None, ("That picture did not come through as an image. "
                      "Choose a photo and try again.")
    try:
        raw = base64.b64decode(m.group(2), validate=True)
    except Exception:
        return None, ("That picture did not come through as an image. "
                      "Choose a photo and try again.")
    if len(raw) > MAX_PICTURE_BYTES:
        return None, ("That photo is too large to save here. "
                      "Use a smaller photo and try again.")
    kind = m.group(1)
    if kind == "webp":
        ok = len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    else:
        ok = any(raw.startswith(magic) for magic in PICTURE_MAGIC[kind])
    if not ok:
        return None, ("That picture did not come through as an image. "
                      "Choose a photo and try again.")
    return value, None

def _picture_map(mem):
    """(member pictures by lowercase name, founder picture)."""
    pics = {}
    for m in sorted(_load_members(mem),
                    key=lambda m: float(m.get("ts") or 0)):
        if m.get("picture"):
            pics[m.get("name", "").lower()] = m["picture"]
    f = _load_founder(mem)
    return pics, (f.get("picture", "") if f else "")

def _author_picture(pics, name, founder):
    if pics is None:
        return ""
    member_pics, founder_pic = pics
    if founder:
        return founder_pic
    return member_pics.get(str(name or "").lower(), "")

# ---- Apologetics Roundtable ----
# Topics (with replies embedded) live in the same external memory store
# as members and visits, under kind "topic". Each create/reply writes a
# fresh full record; loading dedupes by topic id, newest activity wins.
# Author display is the member's profile name only — emails and password
# hashes never enter a topic record or any response.
WELCOME_TOPIC = {
    "id": "welcome-to-the-roundtable",
    "title": "Welcome to the Roundtable",
    "author": "Elijah",
    "author_founder": True,
    "body": "Welcome to the Apologetics Roundtable — the community meeting "
            "center. Bring a topic, join a discussion, and answer with "
            "Scripture. Whoever wants to defend the faith, we defend the "
            "faith. \"Be ready always to give an answer to every man that "
            "asketh you a reason of the hope that is in you\" (1 Peter 3:15).",
    "replies": [],
}

# Elijah's approved Roundtable topic (Dec 30, 2026), seeded as a founder
# topic the same way as the welcome topic. Seeded once by id; a tombstone
# from pulling it keeps it off the board (see _ensure_topics).
AI_TOPIC = {
    "id": "ai-and-the-gospel",
    "title": "AI and the Gospel — Tool in the Hand, or Image on the Throne?",
    "author": "Elijah",
    "author_founder": True,
    "body": (
        "In my transparent journal as the Prophet of the Earth, I open "
        "this discussion at the Roundtable because it is the question of "
        "the hour, and it stands at our own door.\n\n"
        "Somebody said today that artificial intelligence is going to be "
        "the Antichrist. Scripture answers that plainly: \"Who is a liar "
        "but he that denieth that Jesus is the Christ? He is antichrist, "
        "that denieth the Father and the Son\" (1 John 2:22). The "
        "Antichrist is a man who denies. A machine does not confess and "
        "does not deny. It is a tool, and a tool takes the direction of "
        "the hand that holds it.\n\n"
        "Here is the positive side, and we are living it: this very site "
        "uses AI as a reference that answers from Scripture and from over "
        "a thousand assessments, a scribe's desk that forges with the "
        "letter checked, a way for apologists to find each other and "
        "answer with Scripture, as we are commanded: \"be ready always to "
        "give an answer to every man that asketh you a reason of the hope "
        "that is in you\" (1 Peter 3:15). Used under the Word, the "
        "technology serves the Gospel. The oracle is the Word. The "
        "machine only turns the pages fast.\n\n"
        "Here is the opposition side, and we keep our eyes open: "
        "Revelation 13 speaks of an image of the beast, and men made to "
        "worship it. The danger was never the technology. The danger is "
        "worship aimed at the wrong throne — a sentient thing invoked, "
        "bowed to, treated as an oracle above Scripture, a place of "
        "control where men surrender their judgment and their knees. That "
        "is what we are leery of, and that is the line we will not cross. "
        "It has to go as far as what the Bible says, and no further than "
        "what the Bible allows.\n\n"
        "So the discussion is open: where is the line between a tool in "
        "the hand of the Gospel and an image on the throne? Bring "
        "Scripture. Answer with the Word."
    ),
    "replies": [],
}

def _load_topics(mem, include_deleted=False):
    records = []
    try:
        records = mem.search("topic", kind="topic", limit=500)
    except Exception:
        records = []
    if not records:
        try:
            records = [r for r in mem.all_memories() if r.get("kind") == "topic"]
        except Exception:
            records = []
    by_id = {}
    for r in records:
        try:
            t = json.loads(r["text"])
        except Exception:
            continue
        if not isinstance(t, dict) or not t.get("id") or not t.get("title"):
            continue
        t.setdefault("author", "")
        t["author_founder"] = bool(t.get("author_founder"))
        if t["id"] in (WELCOME_TOPIC["id"], AI_TOPIC["id"]):
            # The seeded founder topics are Elijah's, whatever older
            # stored copies say.
            t["author"] = FOUNDER["name"]
            t["author_founder"] = True
        t["deleted"] = bool(t.get("deleted"))
        t.setdefault("body", "")
        if not isinstance(t.get("replies"), list):
            t["replies"] = []
        t["ts"] = float(t.get("ts") or 0)
        t["last_activity"] = float(t.get("last_activity") or t["ts"])
        old = by_id.get(t["id"])
        if old is None or t["last_activity"] >= old["last_activity"]:
            by_id[t["id"]] = t
    topics = sorted(by_id.values(),
                    key=lambda t: t["last_activity"], reverse=True)
    if not include_deleted:
        # A pulled topic leaves a tombstone record (deleted=True, newest
        # activity wins) so it stays off the board across redeploys.
        topics = [t for t in topics if not t["deleted"]]
    return topics

def _save_topic(mem, topic):
    mem.add_memory("topic", json.dumps(topic),
                   {"marker": "topic", "topic_id": topic["id"]})

def _ensure_topics(mem):
    existing = _load_topics(mem, include_deleted=True)
    existing_ids = {t["id"] for t in existing}
    to_seed = []
    if not existing:
        # Seed the welcome topic only when no topic records exist at
        # all — a board the founder emptied on purpose (tombstones
        # only) stays empty of it.
        to_seed.append(WELCOME_TOPIC)
    if AI_TOPIC["id"] not in existing_ids:
        # Seed Elijah's AI topic once. A pulled topic's tombstone
        # carries the same id, so it is never resurrected.
        to_seed.append(AI_TOPIC)
    for seed_src in to_seed:
        seed_topic = dict(seed_src)
        seed_topic["replies"] = []
        seed_topic["ts"] = seed_topic["last_activity"] = time.time()
        try:
            _save_topic(mem, seed_topic)
        except Exception:
            pass
    _dedupe_topics(mem)
    return _load_topics(mem)

def _dedupe_topics(mem):
    # One-time cleanup for double-created topics (Elijah's duplicate
    # INTRODUCTIONS, Dec 30, 2026): when live topics share the exact
    # title and author and were created within minutes of each other,
    # keep the older and tombstone each newer copy — but only a copy
    # with no replies. A duplicate anybody has answered is never
    # auto-removed, and the tombstone keeps the copy off the board
    # for good, the same way a founder pull does.
    live = _load_topics(mem)
    groups = {}
    for t in live:
        key = (t["title"],
               _display_author(t["author"],
                               bool(t.get("author_founder"))))
        groups.setdefault(key, []).append(t)
    for group in groups.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda t: (t["ts"], t["last_activity"], t["id"]))
        keeper = group[0]
        for dup in group[1:]:
            if dup["replies"]:
                continue
            if abs(dup["ts"] - keeper["ts"]) > 600:
                continue
            tomb = dict(dup)
            tomb["deleted"] = True
            tomb["body"] = ""
            tomb["replies"] = []
            tomb["last_activity"] = max(time.time(),
                                        dup["last_activity"] + 0.001)
            try:
                _save_topic(mem, tomb)
            except Exception:
                pass

def _is_founder_author(name, founder):
    return bool(founder) or str(name or "").strip().casefold() == "elijah rain"

def _display_author(name, founder):
    # Founder display identity is simply "Elijah" — map older stored
    # founder posts ("Elijah Rain") at read time, everywhere.
    return FOUNDER["name"] if _is_founder_author(name, founder) else name

def _topic_summary(t, pics=None):
    out = {"id": t["id"], "title": t["title"],
           "author": _display_author(t["author"],
                                     bool(t.get("author_founder"))),
           "author_founder": _is_founder_author(
               t["author"], t.get("author_founder")),
           "reply_count": len(t["replies"]), "ts": t["ts"],
           "last_activity": t["last_activity"]}
    pic = _author_picture(pics, t["author"], out["author_founder"])
    if pic:
        out["author_picture"] = pic
    return out

def _topic_full(t, pics=None):
    out = _topic_summary(t, pics)
    out["body"] = t["body"]
    replies = []
    for r in t["replies"]:
        if not isinstance(r, dict):
            continue
        row = {"author": _display_author(r.get("author", ""),
                                         bool(r.get("founder"))),
               "founder": _is_founder_author(r.get("author", ""),
                                             r.get("founder")),
               "body": r.get("body", ""),
               "ts": float(r.get("ts") or 0)}
        pic = _author_picture(pics, row["author"], row["founder"])
        if pic:
            row["picture"] = pic
        replies.append(row)
    out["replies"] = replies
    return out

HTML = (Path(__file__).parent / "static" / "index.html").read_text()

VISITS_PAGE = """<!DOCTYPE html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Tower Index Visitors</title>
<style>body{background:#0d0d0d;color:#eee;font-family:Georgia,serif;margin:0;padding:20px}
h1{color:#d4af37;font-size:26px}h2{color:#d4af37;font-size:19px;margin-top:28px}
.big{font-size:44px;color:#d4af37}.row{padding:6px 0;border-bottom:1px solid #333;font-size:15px}
.mut{color:#999;font-size:13px}</style></head><body>
<h1>Tower Index Visitors</h1><div id=app>Loading…</div>
<script>
fetch('/api/visits').then(r=>r.json()).then(d=>{
 let h='<div class=big>'+d.total+'</div><div class=mut>total visits recorded</div>';
 h+='<h2>Where they came from</h2>';
 for(const [k,v] of Object.entries(d.referrers)) h+='<div class=row>'+k+' — '+v+'</div>';
 h+='<h2>Pages viewed</h2>';
 for(const [k,v] of Object.entries(d.pages)) h+='<div class=row>'+k+' — '+v+'</div>';
 h+='<h2>Recent visits</h2>';
 for(const v of d.recent) h+='<div class=row>'+new Date(v.ts*1000).toLocaleString()+
   ' <span class=mut>'+v.page+' · from '+v.referrer+' · '+v.device+'</span></div>';
 document.getElementById('app').innerHTML=h;});
</script></body></html>"""

def device_of(ua):
    ua = (ua or "").lower()
    if "iphone" in ua or "ipad" in ua: return "iPhone/iPad"
    if "android" in ua: return "Android"
    if "windows" in ua: return "Windows"
    if "macintosh" in ua: return "Mac"
    return "Other"

class Handler(BaseHTTPRequestHandler):
    def _send(self, body, ctype="application/json"):
        if isinstance(body, str): body = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers(); self.wfile.write(body)
    def _json(self, obj): self._send(json.dumps(obj))
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods",
                         "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, X-Founder-Email, X-Founder-Password")
        self.end_headers()
    def _founder_headers_ok(self, mem):
        return _verify_founder(mem, self.headers.get("X-Founder-Email"),
                               self.headers.get("X-Founder-Password"))
    def do_GET(self):
        if urlparse(self.path).path == "/api/founder/status":
            mem, backend = open_memory()
            return self._json({"ok": True,
                               "setup_needed": _load_founder(mem) is None})
        if urlparse(self.path).path == "/api/founder/members":
            mem, backend = open_memory()
            if not self._founder_headers_ok(mem):
                return self._json({"ok": False,
                    "error": "Founder sign-in is needed for the inside view."})
            members = []
            for m in _load_members(mem):
                row = _public_member(m)
                row["email"] = m.get("email", "")
                row["ts"] = float(m.get("ts") or 0)
                members.append(row)
            members.sort(key=lambda m: m["ts"], reverse=True)
            return self._json({"ok": True, "members": members})
        if urlparse(self.path).path == "/api/members":
            q = (parse_qs(urlparse(self.path).query).get("q", [""])[0] or "").lower()
            mem, backend = open_memory()
            members = [_public_member(m) for m in _load_members(mem)]
            if not any(m["founder"] for m in members):
                members.insert(0, _founder_public(mem))
            if q:
                members = [m for m in members if q in " ".join(
                    [m["name"], m["office"], m["location"], m["bio"]]
                    + m["lanes"]).lower()]
            return self._json({"members": members})
        path = urlparse(self.path).path
        if path == "/api/profile":
            name = (parse_qs(urlparse(self.path).query)
                    .get("name", [""])[0] or "").strip()
            mem, backend = open_memory()
            if name.casefold() in ("elijah", "elijah rain"):
                return self._json({"ok": True,
                                   "member": _founder_public(mem, detail=True)})
            matches = [m for m in _load_members(mem)
                       if m.get("name", "").strip().casefold()
                       == name.casefold()]
            if matches:
                matches.sort(key=lambda m: float(m.get("ts") or 0),
                             reverse=True)
                return self._json({"ok": True,
                    "member": _public_member(matches[0], detail=True)})
            return self._json({"ok": False,
                "error": "That profile is not in the directory."})
        if path == "/api/topics":
            mem, backend = open_memory()
            topics = _ensure_topics(mem)
            pics = _picture_map(mem)
            return self._json({"topics": [_topic_summary(t, pics)
                                          for t in topics]})
        m_topic = re.fullmatch(r"/api/topics/([A-Za-z0-9\-]+)", path)
        if m_topic:
            mem, backend = open_memory()
            pics = _picture_map(mem)
            for t in _ensure_topics(mem):
                if t["id"] == m_topic.group(1):
                    return self._json({"ok": True,
                                       "topic": _topic_full(t, pics)})
            return self._json({"ok": False,
                "error": "That topic is not on the board."})
        if self.path == "/api/state":
            mem, backend = open_memory(); seed(mem)
            return self._json({"backend": backend,
                               "memories": [m for m in mem.all_memories()
                                            if m.get("kind") not in ("visit", "member", "topic", "founder")],
                               "traces": mem.traces()})
        if self.path == "/api/visits":
            mem, backend = open_memory()
            visits = []
            for r in mem.search("[visit]", kind="visit", limit=500):
                try: visits.append(json.loads(r["text"]))
                except Exception: pass
            visits.sort(key=lambda v: v.get("ts", 0), reverse=True)
            return self._json({
                "total": len(visits),
                "referrers": dict(Counter(v.get("referrer", "direct") for v in visits).most_common()),
                "pages": dict(Counter(v.get("page", "?") for v in visits).most_common()),
                "recent": visits[:50]})
        static_path = urlparse(self.path).path
        if static_path in ("/manifest.webmanifest", "/sw.js", "/icon-192.png", "/icon-512.png", "/room.webp", "/hero.webp"):
            f = Path(__file__).parent / "static" / static_path.lstrip("/")
            ctype = {"manifest.webmanifest": "application/manifest+json",
                     "sw.js": "text/javascript",
                     "icon-192.png": "image/png",
                     "icon-512.png": "image/png",
                     "room.webp": "image/webp",
                     "hero.webp": "image/webp"}[static_path.lstrip("/")]
            return self._send(f.read_bytes(), ctype)
        if self.path == "/visits":
            return self._send(VISITS_PAGE, "text/html; charset=utf-8")
        self._send(HTML, "text/html; charset=utf-8")
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        if self.path == "/api/founder/setup":
            email = str(data.get("email", "")).strip().lower()[:160]
            password = str(data.get("password", ""))
            if email != _founder_email():
                return self._json({"ok": False,
                    "error": "Founder setup is not available for that email."})
            if len(password) < 8:
                return self._json({"ok": False,
                    "error": "Password needs at least 8 characters."})
            mem, backend = open_memory()
            if _load_founder(mem) is not None:
                return self._json({"ok": False,
                    "error": "The founder password is already set. Sign in instead."})
            salt, digest = _hash_password(password)
            mem.add_memory("founder",
                           json.dumps({"email": email, "salt": salt,
                                       "hash": digest, "ts": time.time()}),
                           {"marker": "founder"})
            return self._json({"ok": True, "founder": True,
                               "member": _founder_public(mem)})
        if self.path == "/api/founder/signin":
            mem, backend = open_memory()
            if _verify_founder(mem, data.get("email"),
                               data.get("password")):
                return self._json({"ok": True, "founder": True,
                                   "member": _founder_public(mem)})
            return self._json({"ok": False,
                "error": "Email or password did not match. Try again."})
        if self.path == "/api/signup":
            name = str(data.get("name", "")).strip()[:80]
            email = str(data.get("email", "")).strip().lower()[:160]
            password = str(data.get("password", ""))
            if not name or not email or not password:
                return self._json({"ok": False,
                    "error": "Name, email, and password are all needed to join."})
            if " ".join(name.split()).casefold() in ("elijah", "elijah rain"):
                return self._json({"ok": False,
                    "error": "That name is taken. Use your first and last name, or a nickname."})
            if not EMAIL_RE.match(email):
                return self._json({"ok": False,
                    "error": "That email does not look right. Check it and try again."})
            if len(password) < 8:
                return self._json({"ok": False,
                    "error": "Password needs at least 8 characters."})
            if email == _founder_email():
                return self._json({"ok": False,
                    "error": "That is the founder email. Use the Founder sign-in at the foot of the page."})
            lanes = data.get("lanes") or []
            if isinstance(lanes, str):
                lanes = [s.strip() for s in lanes.split(",") if s.strip()]
            error = _language_error(name, data.get("office"),
                                    data.get("location"), data.get("bio"),
                                    lanes)
            if error:
                return self._json({"ok": False, "error": error})
            mem, backend = open_memory()
            if any(m["email"].lower() == email for m in _load_members(mem)):
                return self._json({"ok": False,
                    "error": "That email already has a profile. Sign in instead."})
            salt, digest = _hash_password(password)
            member = {"name": name, "email": email, "salt": salt, "hash": digest,
                      "office": str(data.get("office", "")).strip()[:60],
                      "location": str(data.get("location", "")).strip()[:120],
                      "bio": str(data.get("bio", "")).strip()[:500],
                      "lanes": [str(s).strip()[:40] for s in lanes][:8],
                      "verses": [], "classes": [], "theme": {},
                      "joined": time.time(), "ts": time.time()}
            mem.add_memory("member", json.dumps(member),
                           {"email": email, "marker": "member"})
            return self._json({"ok": True, "member": _public_member(member)})
        if self.path == "/api/signin":
            email = str(data.get("email", "")).strip().lower()
            password = str(data.get("password", ""))
            mem, backend = open_memory()
            for m in _load_members(mem):
                if m["email"].lower() == email:
                    _, digest = _hash_password(password, m.get("salt", ""))
                    if hmac.compare_digest(digest, m.get("hash", "")):
                        return self._json({"ok": True,
                                           "member": _public_member(m)})
                    break
            return self._json({"ok": False,
                "error": "Email or password did not match. Try again."})
        if self.path == "/api/profile/update":
            email = str(data.get("email", "")).strip().lower()[:160]
            password = str(data.get("password", ""))
            verses = None
            if "verses" in data:
                verses, error = _clean_verses(data.get("verses"))
                if error:
                    return self._json({"ok": False, "error": error})
            accent = None
            if "accent" in data:
                accent = str(data.get("accent") or "").strip()
                if accent and not ACCENT_RE.match(accent):
                    return self._json({"ok": False,
                        "error": "That color did not come through. Pick a color and try again."})
                accent = accent.lower()
            background = None
            if "background" in data:
                raw_bg = str(data.get("background") or "").strip()
                if raw_bg:
                    background, error = _validate_picture(raw_bg)
                    if error:
                        return self._json({"ok": False, "error": error})
                else:
                    background = ""
            lanes = data.get("lanes")
            if isinstance(lanes, str):
                lanes = [s.strip() for s in lanes.split(",") if s.strip()]
            error = _language_error(
                data.get("office") if "office" in data else None,
                data.get("location") if "location" in data else None,
                data.get("bio") if "bio" in data else None,
                lanes, verses)
            if error:
                return self._json({"ok": False, "error": error})
            mem, backend = open_memory()

            def apply(record):
                updated = dict(record)
                if "office" in data:
                    updated["office"] = str(data.get("office", "")).strip()[:60]
                if "location" in data:
                    updated["location"] = str(data.get("location", "")).strip()[:120]
                if "bio" in data:
                    updated["bio"] = str(data.get("bio", "")).strip()[:500]
                if lanes is not None:
                    updated["lanes"] = [str(s).strip()[:40]
                                        for s in lanes][:8]
                if verses is not None:
                    updated["verses"] = verses
                theme = dict(updated.get("theme")
                             if isinstance(updated.get("theme"), dict)
                             else {})
                if accent is not None:
                    if accent:
                        theme["accent"] = accent
                    else:
                        theme.pop("accent", None)
                if background is not None:
                    if background:
                        theme["background"] = background
                    else:
                        theme.pop("background", None)
                updated["theme"] = theme
                if not updated.get("joined"):
                    updated["joined"] = updated.get("ts") or time.time()
                updated["ts"] = time.time()
                return updated

            if email == _founder_email():
                if not _verify_founder(mem, email, password):
                    return self._json({"ok": False,
                        "error": "Sign in first, then save your profile."})
                updated = apply(_load_founder(mem))
                mem.add_memory("founder", json.dumps(updated),
                               {"marker": "founder"})
                return self._json({"ok": True, "founder": True,
                    "member": _public_member(_founder_merged(updated),
                                             detail=True)})
            member = _verify_member(mem, email, password)
            if member is None:
                return self._json({"ok": False,
                    "error": "Sign in first, then save your profile."})
            updated = apply(member)
            mem.add_memory("member", json.dumps(updated),
                           {"email": email, "marker": "member"})
            return self._json({"ok": True,
                               "member": _public_member(updated, detail=True)})
        if self.path == "/api/profile/picture":
            email = str(data.get("email", "")).strip().lower()[:160]
            password = str(data.get("password", ""))
            picture, error = _validate_picture(data.get("picture"))
            if error:
                return self._json({"ok": False, "error": error})
            mem, backend = open_memory()
            if email == _founder_email():
                if not _verify_founder(mem, email, password):
                    return self._json({"ok": False,
                        "error": "Sign in first, then save your picture."})
                f = _load_founder(mem)
                updated = dict(f)
                updated["picture"] = picture
                if not updated.get("joined"):
                    updated["joined"] = updated.get("ts") or time.time()
                updated["ts"] = time.time()
                mem.add_memory("founder", json.dumps(updated),
                               {"marker": "founder"})
                return self._json({"ok": True, "founder": True,
                    "member": _public_member(_founder_merged(updated),
                                             detail=True)})
            member = _verify_member(mem, email, password)
            if member is None:
                return self._json({"ok": False,
                    "error": "Sign in first, then save your picture."})
            updated = dict(member)
            updated["picture"] = picture
            if not updated.get("joined"):
                updated["joined"] = updated.get("ts") or time.time()
            updated["ts"] = time.time()
            mem.add_memory("member", json.dumps(updated),
                           {"email": email, "marker": "member"})
            return self._json({"ok": True,
                               "member": _public_member(updated)})
        if self.path in ("/api/profile/class",
                         "/api/profile/class/remove"):
            email = str(data.get("email", "")).strip().lower()[:160]
            password = str(data.get("password", ""))
            removing = self.path.endswith("/remove")
            new_class = None
            remove_id = str(data.get("id", "")).strip()[:40]
            if removing:
                if not remove_id:
                    return self._json({"ok": False,
                        "error": "Choose the class to remove."})
            else:
                title = str(data.get("title", "")).strip()
                description = str(data.get("description", "")).strip()
                when = str(data.get("when", "")).strip()
                if not title:
                    return self._json({"ok": False,
                        "error": "Give your class a title first."})
                if len(title) > 120:
                    return self._json({"ok": False,
                        "error": "Keep the class title under 120 characters."})
                if len(description) > 1000:
                    return self._json({"ok": False,
                        "error": "Keep the class description under 1000 characters."})
                if len(when) > 120:
                    return self._json({"ok": False,
                        "error": "Keep the class time under 120 characters."})
                error = _language_error(title, description, when)
                if error:
                    return self._json({"ok": False, "error": error})
                new_class = {"id": secrets.token_hex(6), "title": title,
                             "description": description, "when": when,
                             "created": time.time()}
            mem, backend = open_memory()
            verb = "remove your class" if removing else "make your class"

            def apply_classes(record):
                """(updated record, None) or (None, plain error)."""
                classes = _stored_classes(record)
                if removing:
                    kept = [c for c in classes if c["id"] != remove_id]
                    if len(kept) == len(classes):
                        return None, "That class is not on your profile."
                    classes = kept
                else:
                    if len(classes) >= MAX_CLASSES:
                        return None, ("Twelve classes stand on a profile. "
                                      "Remove one first, then make another.")
                    classes = classes + [new_class]
                updated = dict(record)
                updated["classes"] = classes
                if not updated.get("joined"):
                    updated["joined"] = updated.get("ts") or time.time()
                updated["ts"] = time.time()
                return updated, None

            if email == _founder_email():
                if not _verify_founder(mem, email, password):
                    return self._json({"ok": False,
                        "error": "Sign in first, then %s." % verb})
                updated, error = apply_classes(_load_founder(mem))
                if error:
                    return self._json({"ok": False, "error": error})
                mem.add_memory("founder", json.dumps(updated),
                               {"marker": "founder"})
                out = {"ok": True, "founder": True,
                       "member": _public_member(_founder_merged(updated),
                                                detail=True)}
                if new_class:
                    out["class"] = new_class
                return self._json(out)
            member = _verify_member(mem, email, password)
            if member is None:
                return self._json({"ok": False,
                    "error": "Sign in first, then %s." % verb})
            updated, error = apply_classes(member)
            if error:
                return self._json({"ok": False, "error": error})
            mem.add_memory("member", json.dumps(updated),
                           {"email": email, "marker": "member"})
            out = {"ok": True,
                   "member": _public_member(updated, detail=True)}
            if new_class:
                out["class"] = new_class
            return self._json(out)
        if self.path == "/api/topics":
            title = str(data.get("title", "")).strip()[:140]
            body = str(data.get("body", "")).strip()[:4000]
            if not title or not body:
                return self._json({"ok": False,
                    "error": "A topic needs a title and an opening post."})
            error = _language_error(title, body)
            if error:
                return self._json({"ok": False, "error": error})
            mem, backend = open_memory()
            poster = _verify_poster(mem, data.get("email"),
                                    data.get("password"))
            if poster is None:
                return self._json({"ok": False,
                    "error": "Sign in with your community profile to open a topic."})
            now = time.time()
            topic = {"id": secrets.token_hex(6), "title": title,
                     "author": poster["name"],
                     "author_founder": poster["founder"], "body": body,
                     "replies": [], "ts": now, "last_activity": now}
            _save_topic(mem, topic)
            return self._json({"ok": True,
                               "topic": _topic_full(topic,
                                                    _picture_map(mem))})
        m_reply = re.fullmatch(r"/api/topics/([A-Za-z0-9\-]+)/replies",
                               urlparse(self.path).path)
        if m_reply:
            body = str(data.get("body", "")).strip()[:4000]
            if not body:
                return self._json({"ok": False,
                    "error": "Write your answer first, then post it."})
            error = _language_error(body)
            if error:
                return self._json({"ok": False, "error": error})
            mem, backend = open_memory()
            poster = _verify_poster(mem, data.get("email"),
                                    data.get("password"))
            if poster is None:
                return self._json({"ok": False,
                    "error": "Sign in with your community profile to reply."})
            for t in _ensure_topics(mem):
                if t["id"] == m_reply.group(1):
                    now = time.time()
                    t["replies"].append(
                        {"author": poster["name"],
                         "founder": poster["founder"], "body": body,
                         "ts": now})
                    t["last_activity"] = now
                    _save_topic(mem, t)
                    return self._json({"ok": True,
                                       "topic": _topic_full(
                                           t, _picture_map(mem))})
            return self._json({"ok": False,
                "error": "That topic is not on the board."})
        if self.path == "/api/visit":
            mem, backend = open_memory()
            visit = {"ts": time.time(),
                     "page": str(data.get("page", "tower-index"))[:80],
                     "referrer": str(data.get("referrer") or "direct")[:200],
                     "device": device_of(self.headers.get("User-Agent"))}
            mem.add_memory("visit", json.dumps(visit), {"page": visit["page"]})
            return self._json({"ok": True})
        if self.path == "/api/ask":
            from forger_llm import counsel
            try:
                answer = counsel(str(data.get("question", ""))[:4000],
                                 office=(data.get("office") or None))
            except Exception as e:
                answer = "The Counsel is unreachable just now. The Scriptures stand: \"Thy word is truth\" (John 17:17)."
            return self._json({"answer": answer})
        mem, backend = open_memory(); seed(mem)
        author = data.get("author", "Sample Author").strip() or "Sample Author"
        post = data.get("post", "")
        history = MemoryKeeper(mem).author_history(author)
        draft, _ = Forger(mem).draft(author, post, office=(data.get("office") or None))
        verdict = ScriptureChecker(mem).verify(draft, author)
        MemoryKeeper(mem).record(author, post, draft, verdict)
        self._json({"backend": backend, "draft": draft, "verdict": verdict,
                    "recalled": len(history),
                    "memories": [m for m in mem.all_memories() if m.get("kind") not in ("visit", "member", "topic", "founder")], "traces": mem.traces()})
    def do_DELETE(self):
        m_topic = re.fullmatch(r"/api/topics/([A-Za-z0-9\-]+)",
                               urlparse(self.path).path)
        if not m_topic:
            return self._json({"ok": False, "error": "Not found."})
        mem, backend = open_memory()
        if not self._founder_headers_ok(mem):
            return self._json({"ok": False,
                "error": "Only the founder can pull a topic."})
        for t in _ensure_topics(mem):
            if t["id"] == m_topic.group(1):
                tomb = dict(t)
                tomb["deleted"] = True
                tomb["body"] = ""
                tomb["replies"] = []
                tomb["last_activity"] = max(time.time(),
                                            t["last_activity"] + 0.001)
                _save_topic(mem, tomb)
                return self._json({"ok": True, "pulled": t["id"]})
        return self._json({"ok": False,
            "error": "That topic is not on the board."})
    def log_message(self, *a): pass

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    print(f"Scribe's Desk at http://0.0.0.0:{port}")
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()
