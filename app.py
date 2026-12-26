"""Web UI: stdlib http server + single HTML page. Dark/gold.
Run: python3 app.py  ->  http://localhost:8765"""
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from memory import open_memory
from agents import Forger, ScriptureChecker, MemoryKeeper
from seed import seed

HTML = (Path(__file__).parent / "static" / "index.html").read_text()

class Handler(BaseHTTPRequestHandler):
    def _json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path == "/api/state":
            mem, backend = open_memory(); seed(mem)
            return self._json({"backend": backend,
                               "memories": mem.all_memories(),
                               "traces": mem.traces()})
        body = HTML.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        mem, backend = open_memory(); seed(mem)
        author = data.get("author", "Sample Author").strip() or "Sample Author"
        post = data.get("post", "")
        history = MemoryKeeper(mem).author_history(author)
        draft, _ = Forger(mem).draft(author, post, office=(data.get("office") or None))
        verdict = ScriptureChecker(mem).verify(draft, author)
        MemoryKeeper(mem).record(author, post, draft, verdict)
        self._json({"backend": backend, "draft": draft, "verdict": verdict,
                    "recalled": len(history),
                    "memories": mem.all_memories(), "traces": mem.traces()})
    def log_message(self, *a): pass

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    print(f"Scribe's Desk at http://0.0.0.0:{port}")
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()
