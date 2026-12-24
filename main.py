"""CLI demo: paste a post -> Forger -> Checker -> Memory Keeper -> trace.
Run it twice with the same author: the second run recalls the first."""
import argparse
from memory import open_memory
from agents import Forger, ScriptureChecker, MemoryKeeper
from seed import seed

def run(author, post):
    mem, backend = open_memory()
    seed(mem)
    print(f"=== Scribe's Desk (memory backend: {backend}) ===")
    forger, checker, keeper = Forger(mem), ScriptureChecker(mem), MemoryKeeper(mem)
    history = keeper.author_history(author)
    print(f"[Memory Keeper] Prior assessments of {author}: {len(history)}")
    for h in history:
        print(f"  - memory #{h['id']}: {h['text'][:90]}")
    draft, _ = forger.draft(author, post)
    print("\n--- Draft ---\n" + draft)
    verdict = checker.verify(draft, author)
    print("--- Checker findings ---")
    for f in verdict["findings"]:
        print(f"  {'PASS' if f['ok'] else 'FAIL'}  {f['rule']}: {f['detail']}")
    keeper.record(author, post, draft, verdict)
    print("\n--- Decision trace (shared memory) ---")
    for t in mem.traces(limit=8):
        print(f"  [{t['agent']}] {t['decision']} — {t['reason']}")
    return verdict

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--author", default="Sample Author A")
    ap.add_argument("--post", default="A sample post presenting a doctrinal claim.")
    a = ap.parse_args()
    run(a.author, a.post)
