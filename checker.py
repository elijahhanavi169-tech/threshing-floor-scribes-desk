"""Scripture Checker rules — the locked template, as code.

Each check returns structured findings so the decision trace can show
exactly which rule fired and why a draft changed.
"""
import re

def check_draft(draft):
    findings = []
    def add(rule, ok, detail):
        findings.append({"rule": rule, "ok": ok, "detail": detail})

    # Zero standalone "if" (locked Oct 9 rule; KJV quotes cleaned too)
    ifs = re.findall(r"(?i)\bif\b", draft)
    add("zero-if", not ifs,
        f"{len(ifs)} standalone 'if' found" if ifs else "no standalone 'if'")

    # Exactly four Scriptural Pillars
    pillars = draft.count("📄")
    add("four-pillars", pillars == 4, f"{pillars} Pillars found, exactly 4 required")

    # Exodus 20:16 false-witness correction present in Exposure
    add("exodus-20-16", "Exodus 20:16" in draft or "false witness" in draft.lower(),
        "Exodus 20:16 cited" if "Exodus 20:16" in draft else "Exodus 20:16 missing")

    # Bare naming line
    naming = re.search(r"Yeshua Jesus Christ is the [A-Z]", draft)
    add("naming-line", bool(naming),
        "bare naming line present" if naming else "naming line missing or not bare")

    # No "brother/sister" address (KJV quote usage excepted — flagged for review)
    addr = re.findall(r"(?i)\b(brother|sister)\b(?!\s+(?:in|of)\s+(?:christ|the lord))", draft)
    add("no-brother-address", not addr,
        f"'{addr[0]}' address found" if addr else "no brother/sister address")

    # No chaff clause (removed Oct 21)
    add("no-chaff-clause", "chaff blows away" not in draft.lower(),
        "chaff clause present" if "chaff blows away" in draft.lower() else "no chaff clause")

    # Distinct persons: never name the Son "Ancient of Days"
    collapse = re.search(r"(Yeshua|Jesus|Christ)[^.]{0,40}Ancient of Days", draft)
    add("distinct-persons", not collapse,
        "Son named Ancient of Days — persons collapsed" if collapse
        else "persons distinct")

    # Tower + threshing floor framing
    add("tower-framing", "Tower of" in draft and "threshing floor" in draft.lower(),
        "Tower/threshing-floor framing present"
        if "Tower of" in draft else "Tower framing missing")

    return {"passed": all(f["ok"] for f in findings), "findings": findings}
