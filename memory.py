"""Shared-memory abstraction for the Scribe's Desk.

One interface, two backends:
- LocalMemory: JSON file store. Runs anywhere, no key. Used for the demo
  and as the offline fallback.
- MekoMemory: client for the Meko MCP endpoint
  (https://mcp.mekodata.ai/mcp, JSON-RPC 2.0 over HTTP with SSE
  responses). Needs MEKO_API_KEY in the environment. The endpoint,
  initialize, tools/list, and tool names were verified live; the
  response parsing here is defensive and unit-tested with a mocked
  transport.

Every agent reads and writes through this interface, so swapping the
backend swaps the memory for all three agents at once. That is the
ContextCon point: one agent's learning becomes every agent's advantage.
"""
import http.client, json, os, time, urllib.request, urllib.error
from pathlib import Path

class MemoryStore:
    """Interface every backend implements."""
    def add_memory(self, kind, text, metadata=None): raise NotImplementedError
    def search(self, query, kind=None, limit=10): raise NotImplementedError
    def add_trace(self, agent, decision, reason, refs=None): raise NotImplementedError
    def traces(self, limit=50): raise NotImplementedError
    def all_memories(self): raise NotImplementedError

class LocalMemory(MemoryStore):
    def __init__(self, path=None):
        self.path = Path(path or Path(__file__).parent / "data" / "memory.json")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self.db = json.loads(self.path.read_text())
        else:
            self.db = {"memories": [], "traces": []}
            self._save()
    def _save(self):
        self.path.write_text(json.dumps(self.db, indent=2))
    def add_memory(self, kind, text, metadata=None):
        rec = {"id": len(self.db["memories"]) + 1, "kind": kind, "text": text,
               "metadata": metadata or {}, "ts": time.time()}
        self.db["memories"].append(rec); self._save(); return rec
    def search(self, query, kind=None, limit=10):
        q = query.lower()
        hits = [m for m in self.db["memories"]
                if (kind is None or m["kind"] == kind)
                and (q in m["text"].lower()
                     or q in json.dumps(m["metadata"]).lower())]
        return hits[-limit:]
    def add_trace(self, agent, decision, reason, refs=None):
        rec = {"id": len(self.db["traces"]) + 1, "agent": agent,
               "decision": decision, "reason": reason, "refs": refs or [],
               "ts": time.time()}
        self.db["traces"].append(rec); self._save(); return rec
    def traces(self, limit=50):
        return self.db["traces"][-limit:]
    def all_memories(self):
        return list(self.db["memories"])

class MekoMemory(MemoryStore):
    """Meko MCP client (Yugabyte context engine).

    Talks JSON-RPC 2.0 over HTTP to https://mcp.mekodata.ai/mcp.
    Responses may be plain JSON or SSE ('data: ' lines); both are
    handled. Auth is a Bearer MEKO_API_KEY. Verified live: initialize
    works statelessly (no session header needed), tools/list works,
    and the tools used here are memory_add, memory_search,
    memory_get_all, and conversation_create.

    Records are stored as memory text prefixed '[kind] ' with the
    metadata JSON appended, so search results can be parsed back into
    the same {id, kind, text, metadata, ts} shape LocalMemory returns.
    """
    ENDPOINT = os.environ.get("MEKO_MCP_URL", "https://mcp.mekodata.ai/mcp")
    AGENT_ID = "scribes-desk"
    USER_AGENT = "scribes-desk/1.0"

    def __init__(self, api_key=None, datapack_id=None):
        self.api_key = api_key or os.environ.get("MEKO_API_KEY")
        # datapack_id kept for call-site compatibility; the MCP endpoint
        # scopes memory by API key + conversation, not datapack id.
        self.datapack_id = datapack_id or os.environ.get("MEKO_DATAPACK_ID")
        if not self.api_key:
            raise MekoUnavailable("MEKO_API_KEY not set")
        self._rpc_id = 0
        self._initialized = False
        self._conversation_id = None

    # -- transport ----------------------------------------------------
    def _rpc(self, method, params=None):
        self._rpc_id += 1
        payload = {"jsonrpc": "2.0", "id": self._rpc_id,
                   "method": method, "params": params or {}}
        headers = {"Authorization": f"Bearer {self.api_key}",
                   "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream",
                   "User-Agent": self.USER_AGENT}
        last = None
        for attempt in range(3):
            try:
                raw, ctype = self._post(payload, headers)
                if raw.strip():
                    return self._parse_rpc_body(raw, ctype)
                last = MekoUnavailable("empty response from Meko MCP endpoint")
            except Exception as e:  # transport flakiness on SSE endpoint
                last = e if isinstance(e, MekoUnavailable) else MekoUnavailable(str(e))
        raise last

    def _post(self, payload, headers):
        # requests handles Meko's chunked SSE stream reliably; urllib
        # fallback keeps the repo runnable with stdlib only.
        try:
            import requests
            r = requests.post(self.ENDPOINT, json=payload, headers=headers, timeout=30)
            return r.text, r.headers.get("Content-Type", "")
        except ImportError:
            pass
        req = urllib.request.Request(
            self.ENDPOINT, method="POST", data=json.dumps(payload).encode(),
            headers={**headers, "Connection": "close"})
        with urllib.request.urlopen(req, timeout=30) as r:
            ctype = r.headers.get("Content-Type", "")
            try:
                raw = r.read().decode("utf-8", "replace")
            except http.client.IncompleteRead as e:
                raw = (e.partial or b"").decode("utf-8", "replace")
            return raw, ctype

    @staticmethod
    def _parse_rpc_body(raw, content_type=""):
        """Parse a JSON-RPC response body: plain JSON or SSE frames."""
        text = (raw or "").strip()
        if not text:
            raise MekoUnavailable("empty response from Meko MCP endpoint")
        payload = None
        if "text/event-stream" in content_type or text.startswith(("data:", "event:")):
            for line in text.splitlines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if not chunk or chunk == "[DONE]":
                    continue
                try:
                    obj = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                # Keep the last frame carrying a result or an error.
                if isinstance(obj, dict) and ("result" in obj or "error" in obj):
                    payload = obj
            if payload is None:
                raise MekoUnavailable("no JSON-RPC result in SSE response")
        else:
            try:
                payload = json.loads(text)
            except json.JSONDecodeError as e:
                raise MekoUnavailable(f"unparseable Meko response: {e}") from e
        if isinstance(payload, dict) and payload.get("error"):
            err = payload["error"]
            msg = err.get("message", err) if isinstance(err, dict) else err
            raise MekoUnavailable(f"Meko MCP error: {msg}")
        if isinstance(payload, dict) and "result" in payload:
            return payload["result"]
        return payload

    def _tool(self, name, arguments):
        if not self._initialized:
            self._rpc("initialize", {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "scribes-desk", "version": "1.0"}})
            self._initialized = True
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        if isinstance(result, dict) and result.get("isError"):
            raise MekoUnavailable(f"Meko tool {name} returned an error: "
                                  f"{self._payload_text(result)[:300]}")
        return result

    def _conversation(self):
        """Lazily create (once) the conversation memories attach to."""
        if self._conversation_id:
            return self._conversation_id
        result = self._tool("conversation_create", {})
        cid = self._find_id(self._payload(result))
        if not cid:
            # Last resort: an id embedded in a text payload.
            import re
            m = re.search(r"[0-9a-f]{8}-[0-9a-f-]{27,}", self._payload_text(result))
            cid = m.group(0) if m else None
        if not cid:
            raise MekoUnavailable("conversation_create returned no conversation id")
        self._conversation_id = cid
        return cid

    # -- payload parsing (defensive: shapes vary by tool) -------------
    @staticmethod
    def _payload(result):
        """Best-effort structured payload from an MCP tool result."""
        if isinstance(result, dict):
            if result.get("structuredContent") is not None:
                return result["structuredContent"]
            texts = [c.get("text", "") for c in result.get("content") or []
                     if isinstance(c, dict) and c.get("type") == "text"]
            for t in texts:
                try:
                    return json.loads(t)
                except (json.JSONDecodeError, TypeError):
                    continue
            if texts:
                return "\n".join(texts)
        return result

    @staticmethod
    def _payload_text(result):
        payload = MekoMemory._payload(result)
        return payload if isinstance(payload, str) else json.dumps(payload)

    @classmethod
    def _find_id(cls, payload):
        if isinstance(payload, dict):
            for key in ("conversation_id", "conversationId", "id"):
                if payload.get(key):
                    return str(payload[key])
            for value in payload.values():
                found = cls._find_id(value)
                if found:
                    return found
        elif isinstance(payload, list):
            for item in payload:
                found = cls._find_id(item)
                if found:
                    return found
        return None

    @classmethod
    def _items(cls, payload):
        """Normalize a payload into a list of raw memory items."""
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            for key in ("memories", "results", "items", "data", "memory"):
                if key in payload:
                    items = cls._items(payload[key])
                    if items:
                        return items
            if any(k in payload for k in ("text", "content", "memory_text")):
                return [payload]
        if isinstance(payload, str) and payload.strip():
            return [payload]
        return []

    @classmethod
    def _record(cls, item, default_kind=None):
        """Parse one raw item into the LocalMemory record shape."""
        rec_id, kind, text, metadata, ts = None, default_kind, "", {}, None
        if isinstance(item, dict):
            rec_id = item.get("id") or item.get("memory_id") or item.get("memoryId")
            text = (item.get("text") or item.get("content")
                    or item.get("memory_text") or item.get("memory")
                    or item.get("value") or item.get("data") or "")
            kind = item.get("kind") or kind
            metadata = item.get("metadata") or {}
            ts = item.get("ts") or item.get("created_at") or item.get("createdAt")
        elif isinstance(item, str):
            text = item
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except json.JSONDecodeError:
                metadata = {}
        if not isinstance(metadata, dict):
            metadata = {}
        # Undo the '[kind] text\nMetadata: {json}' storage format.
        if isinstance(text, str) and text.startswith("[") and "] " in text:
            head, rest = text[1:].split("] ", 1)
            if head and " " not in head:
                kind, text = head, rest
        if isinstance(text, str) and "\nMetadata: " in text:
            text, _, meta_json = text.rpartition("\nMetadata: ")
            try:
                parsed = json.loads(meta_json)
                if isinstance(parsed, dict):
                    metadata = {**metadata, **parsed}
            except json.JSONDecodeError:
                pass
        return {"id": rec_id, "kind": kind or "memory", "text": text,
                "metadata": metadata, "ts": ts}

    # -- MemoryStore interface ----------------------------------------
    def add_memory(self, kind, text, metadata=None):
        metadata = metadata or {}
        stored = f"[{kind}] {text}\nMetadata: {json.dumps(metadata)}"
        result = self._tool("memory_add", {
            "text": stored,
            "conversation_id": self._conversation(),
            "agent_id": self.AGENT_ID})
        rec_id = self._find_id(self._payload(result))
        return {"id": rec_id, "kind": kind, "text": text,
                "metadata": metadata, "ts": time.time()}

    def search(self, query, kind=None, limit=10):
        result = self._tool("memory_search", {
            "query": query,
            "conversation_id": self._conversation(),
            "agent_id": self.AGENT_ID})
        records = [self._record(item, default_kind=kind)
                   for item in self._items(self._payload(result))]
        if kind:
            records = [r for r in records if r["kind"] == kind]
        return records[-limit:] if limit else records

    def add_trace(self, agent, decision, reason, refs=None):
        return self.add_memory(
            "trace", f"{agent}: {decision} — {reason}",
            {"agent": agent, "decision": decision, "reason": reason,
             "refs": refs or []})

    def traces(self, limit=50):
        out = []
        for r in self.search("[trace]", kind="trace", limit=limit):
            meta = r["metadata"]
            out.append({"id": r["id"],
                        "agent": meta.get("agent", ""),
                        "decision": meta.get("decision", r["text"]),
                        "reason": meta.get("reason", ""),
                        "refs": meta.get("refs", []),
                        "ts": r["ts"]})
        return out

    def all_memories(self):
        try:
            result = self._tool("memory_get_all", {
                "conversation_id": self._conversation(),
                "agent_id": self.AGENT_ID})
            records = [self._record(item)
                       for item in self._items(self._payload(result))]
            records = [r for r in records if r["kind"] != "trace"]
            if records:
                return records
        except MekoUnavailable:
            pass
        return [r for r in self.search("", limit=200) if r["kind"] != "trace"]

class MekoUnavailable(RuntimeError):
    pass

def open_memory():
    """Meko when a key is present, local JSON otherwise. Same interface."""
    if os.environ.get("MEKO_API_KEY"):
        try:
            return MekoMemory(), "meko"
        except MekoUnavailable:
            pass
    return LocalMemory(), "local"
