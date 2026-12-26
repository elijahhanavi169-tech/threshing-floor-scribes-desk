"""Real drafting: Gemini writes the assessment, Checker verifies it.

The Forger reads the post, the locked template, and shared-memory
context (office appointment, author history, locked rules), then
drafts. The Checker measures the draft; failures go back to the
model with the findings for one revision pass.
"""
import json, os, sys, urllib.request, urllib.error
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
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read()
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
