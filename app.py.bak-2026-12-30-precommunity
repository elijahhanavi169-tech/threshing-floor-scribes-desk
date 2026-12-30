"""Web UI: stdlib http server + single HTML page. Dark/gold.
Run: python3 app.py  ->  http://localhost:8765"""
import json, os, time
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from memory import open_memory
from agents import Forger, ScriptureChecker, MemoryKeeper
from seed import seed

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
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
    def do_GET(self):
        if self.path == "/api/state":
            mem, backend = open_memory(); seed(mem)
            return self._json({"backend": backend,
                               "memories": [m for m in mem.all_memories() if m.get("kind") != "visit"],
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
        if self.path in ("/manifest.webmanifest", "/sw.js", "/icon-512.png", "/room.webp"):
            f = Path(__file__).parent / "static" / self.path.lstrip("/")
            ctype = {"manifest.webmanifest": "application/manifest+json",
                     "sw.js": "text/javascript",
                     "icon-512.png": "image/png",
                     "room.webp": "image/webp"}[self.path.lstrip("/")]
            return self._send(f.read_bytes(), ctype)
        if self.path == "/visits":
            return self._send(VISITS_PAGE, "text/html; charset=utf-8")
        self._send(HTML, "text/html; charset=utf-8")
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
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
                    "memories": [m for m in mem.all_memories() if m.get("kind") != "visit"], "traces": mem.traces()})
    def log_message(self, *a): pass

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    print(f"Scribe's Desk at http://0.0.0.0:{port}")
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()
