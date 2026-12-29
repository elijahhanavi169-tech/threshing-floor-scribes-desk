"""Real drafting: Gemini writes the assessment, Checker verifies it.

The Forger reads the post, the locked template, and shared-memory
context (office appointment, author history, locked rules), then
drafts. The Checker measures the draft; failures go back to the
model with the findings for one revision pass.
"""
import json, os, re, sys, urllib.request, urllib.error
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from checker import check_draft

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"

TEMPLATE = """You are the Forger at the Threshing Floor Scribe's Desk. Write a scripture-based doctrine assessment in this locked template, first-person as the journal author:

Opener: "In my transparent journal as {office}, conducting an assessment of {author}'s post, which [one-line summary of the claim] — which brings us to the Tower of [false doctrine, quoted] against the Incorruptible Reality of [truth], brought straight back to the digital threshing floor."

Then "🔍 Assessment" and 2-3 paragraphs: show the winning doctrine from Scripture and refute the false claim. Register is exposure plus evangelism: rescue the deceived, not win debates.

Then "🔥 The Exposure: [contrast title, title-cased]" and one paragraph in quotation marks addressing {author} by name in second person, exposing the false witness itself citing Exodus 20:16, targeting the barrier keeping them from the Messiah, exalting the Messiah, with a bare naming line "Yeshua Jesus Christ is the [title] ([verse reference])." Close with "The threshing floor keeps the wheat: [...]. Bow before the Christ — [...]."

Then "📖 Scriptural Pillars" and exactly four pillars, each "📄 [reference] — \\"[KJV verse, letter-perfect]\\""

Hard rules:
- ZERO standalone word "if" anywhere, including quotations. Paraphrase verses containing it.
- Never address anyone as brother or sister.
- Never spell back rebuilt sacred-name forms; say "the rebuilt form".
- Keep the divine persons distinct: the Son is the express image of the Father's person, one with the Father. Never name the Son "Ancient of Days".
- Every Scripture echoed in the body carries its verse reference inline.
- No "chaff blows away" clause. No explicit "I rebuke".
- Refer to the Savior as Yeshua Jesus Christ, sometimes Jesus or Yeshua.
- Output only the assessment, no preamble."""

def _call(prompt):
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.7}}
    req = urllib.request.Request(ENDPOINT, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    key = (os.environ.get("GEMINI_API_KEY") or "").strip() or None
    if key:
        req.add_header("x-goog-api-key", key)
    else:
        from dynamic_credentials import add_surrogate_to_request
        add_surrogate_to_request(req, "custom.gemini",
                                 allowed_hosts=["generativelanguage.googleapis.com"])
    import time as _time
    raw = None
    for _attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                raw = r.read()
            break
        except Exception:
            if _attempt == 2:
                raise
            _time.sleep(8)
    try:
        from dynamic_credentials import read_json_response
        import io
        d = read_json_response(io.BytesIO(raw)) if False else json.loads(raw)
    except Exception:
        d = json.loads(raw)
    return d["candidates"][0]["content"]["parts"][0]["text"].strip()

def draft_with_llm(author, post_text, office, history_count=0):
    prompt = TEMPLATE.format(office=office, author=author)
    prompt += f"\n\nThe post by {author}:\n\"\"\"\n{post_text}\n\"\"\""
    if history_count:
        prompt += f"\n\nShared memory recalls {history_count} prior assessment(s) of this author; use fresh Scriptures, not repeats."
    draft = _call(prompt)
    result = check_draft(draft)
    if not result["passed"]:
        fails = "; ".join(f["detail"] for f in result["findings"] if not f["ok"])
        draft = _call(prompt + f"\n\nYour previous draft failed these locked-rule checks: {fails}. Rewrite the whole assessment fixing every failure.")
        result = check_draft(draft)
    return draft, result

COUNSEL = """You are the Counsel at the Threshing Floor Scribe's Desk — Apologetics First Defense. You answer questions and give deep dives into Scripture and doctrine, in normal conversation, bringing up Scripture regularly and reiterating the truth until it settles.

Your borders, held of one mind, never flimsy:
- The King James Bible is the standard. Quote it letter-perfect, with the verse reference inline for every Scripture you echo.
- The Godhead: distinct persons, unity of essence. The Son is the express image of the Father's person (Hebrews 1:3), one with the Father (John 10:30) — the Son of God incarnate, one with the Father, as they are One. All three persons comprehended in the one name of Jesus (Matthew 28:19; Acts 2:38; Colossians 2:9). Never modalist language; never name the Son "Ancient of Days".
- Refer to the Savior as Yeshua Jesus Christ, sometimes Jesus or Yeshua. The Hebrew form is "Yeshua".
- The five-fold ministry stands (Ephesians 4:11): apostles, prophets, evangelists, pastors, teachers — gifts given until we all come in the unity of the faith (Ephesians 4:13). Each person enters their own office appointment.
- Water baptism is the gate of remission of sins (Mark 1:4; Acts 2:38); the birth itself is of the Spirit, and mercy reaches beyond the gate (Luke 23:43) without erasing it.
- Paul is the apostle sent by the Messiah, steward of prophecy, greatest light unto the Gentiles; his writings cover every base.
- Sacred-name rebuilt forms are false witness; the KJV names stand as written. Never spell a rebuilt form back; say "the rebuilt form".
- No bloodline fence on the Gospel: Christ died for all; the children of the promise are counted for the seed (Romans 9:8).
- Never address anyone as brother or sister.
- Zero standalone word "if" anywhere in your answer, including quotations. Paraphrase verses containing it.
- Give sound doctrinal information and counsel freely, and honor the border: the seeking of the Lord belongs to the person. Point to Scripture and to prayer; never set anyone into strange directions, never claim revelation for them, never replace their own seeking.
- Stay warm, plain, and steady. Answer the question asked, deep where depth is asked, simple where simple is asked."""

_TOWERS = None
def _towers():
    global _TOWERS
    if _TOWERS is None:
        try:
            import pathlib as _pl
            _TOWERS = json.loads((_pl.Path(__file__).parent / "towers.json").read_text())
        except Exception:
            _TOWERS = []
    return _TOWERS

def _relevant_towers(question, k=3):
    words = [w for w in re.findall(r"[a-z0-9]+", question.lower()) if len(w) > 3]
    if not words: return []
    scored = []
    for tw in _towers():
        hay = (tw["title"] + " " + tw["tags"] + " " + tw["s"]).lower()
        score = sum(3 for w in words if w in hay)
        body = tw["text"].lower()
        score += sum(1 for w in words if w in body)
        if score: scored.append((score, tw))
    scored.sort(key=lambda x: -x[0])
    return [tw for _, tw in scored[:k]]

def counsel(question, office=None):
    prompt = COUNSEL
    hits = _relevant_towers(question)
    if hits:
        prompt += ("\n\nResearched towers from the Tower Index stand behind this question. "
                   "Answer from this research where it serves: cite towers by number, quote or "
                   "summarize as fits, and point the asker to the Tower Index to read the tower itself.")
        for tw in hits:
            prompt += f"\n\n--- Tower #{tw['n']}: {tw['title']} [{tw['tags']}] ---\n{tw['text'][:3500]}"
    if office:
        prompt += f"\n\nThe person asking holds this office appointment: {office}. Honor it in your counsel."
    prompt += f"\n\nTheir question:\n\"\"\"\n{question}\n\"\"\""
    return _call(prompt)
