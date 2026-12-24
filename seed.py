"""Seed anonymized sample data: generic authors, locked rules.
No real people, no private information."""
from memory import open_memory

SAMPLES = [
    ("assessment", "Assessment of Sample Author A: Tower of the Added Book. Verdict pass.",
     {"author": "Sample Author A", "topic": "added scripture", "verdict": "pass"}),
    ("assessment", "Assessment of Sample Author B: Tower of the Rebuilt Form. Verdict pass.",
     {"author": "Sample Author B", "topic": "sacred-name claim", "verdict": "pass"}),
    ("assessment", "Assessment of Sample Author C: Tower of the Buffet Bible. Verdict needs-revision, zero-if flagged.",
     {"author": "Sample Author C", "topic": "rejecting Paul", "verdict": "needs-revision"}),
    ("rule", "Zero standalone 'if' anywhere in a draft, including cleaned KJV quotes.", {}),
    ("rule", "Exactly four Scriptural Pillars, KJV letter-perfect, one per line with the scroll marker.", {}),
    ("rule", "Exposure cites Exodus 20:16 and addresses the author by name in second person.", {}),
    ("rule", "Naming line is bare: 'Yeshua Jesus Christ is the [title].' Persons stay distinct.", {}),
    ("rule", "Never address anyone as brother or sister in a draft.", {}),
]

def seed(memory):
    if memory.all_memories():
        return 0
    for kind, text, meta in SAMPLES:
        memory.add_memory(kind, text, meta)
    memory.add_trace("Memory Keeper", "Seeded sample rules and assessments",
                     "Demo dataset: anonymized, generic authors only")
    return len(SAMPLES)

if __name__ == "__main__":
    mem, backend = open_memory()
    print(f"backend={backend} seeded={seed(mem)}")
