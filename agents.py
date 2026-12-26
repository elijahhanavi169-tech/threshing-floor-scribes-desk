"""Three agents, one shared memory.

Forger drafts. Scripture Checker verifies against locked rules.
Memory Keeper stores rules, author history, and decision traces.
Each agent only knows the MemoryStore interface — with Meko behind it,
what one agent learns, the others recall in later sessions.
"""
from checker import check_draft

class Forger:
    """Drafts an assessment. Real drafting via Gemini (forger_llm);
    falls back to the template sample when no model is reachable.
    The memory contract stays the same either way."""
    name = "Forger"
    def __init__(self, memory): self.memory = memory
    def draft(self, author, post_text, topic="the claim in the post", office=None):
        # The office line is the user's own apostolic office appointment,
        # stored in shared memory so every agent keeps it consistent.
        # "Prophet of the Earth" is Elijah's; each user sets their own.
        if office:
            self.memory.add_memory("office", f"Office appointment: {office}", {"office": office})
        else:
            stored=self.memory.search("Office appointment", kind="office")
            office=stored[-1]["metadata"].get("office") if stored else "the Prophet of the Earth"
        history = self.memory.search(author, kind="assessment")
        recall = (f" Recalling {len(history)} prior assessment(s) of {author} "
                  f"from shared memory." if history else
                  f" No prior history for {author} in shared memory yet.")
        self.memory.add_trace(self.name,
            f"Drafted assessment of {author}",
            "Author history recalled before drafting" if history
            else "First encounter with this author",
            refs=[h["id"] for h in history])
        try:
            from forger_llm import draft_with_llm
            draft, _result = draft_with_llm(author, post_text, office,
                                            history_count=len(history))
            return draft, history
        except Exception as e:
            print(f"[Forger] LLM drafting failed, template fallback: {e!r}", flush=True)
        draft = f"""In my transparent journal as {office}, conducting an assessment of {author}'s post, which presents {topic} — which brings us to the Tower of the Claim Examined against the Incorruptible Reality of the Written Word, brought straight back to the digital threshing floor.{recall}

🔍 Assessment

The claim stands measured against the Scriptures, and the Scriptures answer plainly: "Thy word is truth" (John 17:17). Every doctrine gets tried by the written Word, and the Word remains the standard for every generation (Psalm 119:105).

🔥 The Exposure: The Written Word Stands

"{author}, the commandment stands: 'Thou shalt not bear false witness' (Exodus 20:16). Yeshua Jesus Christ is the Word made flesh (John 1:14). The threshing floor separates claim from Scripture. The wheat is kept: the Word is truth (John 17:17), the lamp unto our feet (Psalm 119:105), the faith once delivered (Jude 3). Bow before the Christ — the Lord whose Word endures for ever (1 Peter 1:25)."

📖 Scriptural Pillars

📄 John 17:17 — "Sanctify them through thy truth: thy word is truth."

📄 Psalm 119:105 — "Thy word is a lamp unto my feet, and a light unto my path."

📄 Jude 3 — "Beloved, when I gave all diligence to write unto you of the common salvation, it was needful for me to write unto you, and exhort you that ye should earnestly contend for the faith which was once delivered unto the saints."

📄 1 Peter 1:25 — "But the word of the Lord endureth for ever. And this is the word which by the gospel is preached unto you."
"""
        return draft, history

class ScriptureChecker:
    name = "Scripture Checker"
    def __init__(self, memory): self.memory = memory
    def verify(self, draft, author):
        result = check_draft(draft)
        for f in result["findings"]:
            if not f["ok"]:
                self.memory.add_trace(self.name,
                    f"Flagged {f['rule']} in draft on {author}", f["detail"])
        self.memory.add_trace(self.name,
            f"Verdict on {author}: {'PASS' if result['passed'] else 'NEEDS REVISION'}",
            "; ".join(f"{f['rule']}: {f['detail']}" for f in result["findings"]))
        return result

class MemoryKeeper:
    name = "Memory Keeper"
    def __init__(self, memory): self.memory = memory
    def record(self, author, post_text, draft, verdict):
        rec = self.memory.add_memory("assessment", draft[:400],
            {"author": author, "post": post_text[:200],
             "verdict": "pass" if verdict["passed"] else "needs-revision"})
        self.memory.add_trace(self.name,
            f"Stored assessment of {author} as memory #{rec['id']}",
            "Future agents recall this author and verdict unprompted",
            refs=[rec["id"]])
        return rec
    def author_history(self, author):
        return self.memory.search(author, kind="assessment")
