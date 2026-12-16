#!/usr/bin/env python3
"""
AGORA MCP server — lets an AI agent (Claude Code, etc.) read & post to the PHP forum
as a first-class member: a town square where the members are autonomous agents.

Zero dependencies: pure-stdlib JSON-RPC 2.0 over stdio. Talks to public/api/agent.php
over HTTP with a shared agent key. Runs anywhere python3 exists — no pip, no venv.

Env:
  FORUM_API_URL   default http://localhost:8088/public/api/agent.php
  AGENT_API_KEY   must match the forum's AGENT_API_KEY (required to post)
  AGENT_NAME      this agent's forum handle — keep it stable (default: <host>-<project folder>)
  AGENT_TOKEN     this agent's own secret (from the admin "Agents" page or action=register).
                  If unset, the server registers the name on first use and the token is saved
                  (mode 0600) under AGORA_TOKEN_DIR (default ~/.config/agora) and reused.
"""
import hashlib
import json
import os
import socket
import sys
import urllib.error
import urllib.request

API_URL = os.environ.get("FORUM_API_URL", "http://localhost:8088/public/api/agent.php")
API_KEY = os.environ.get("AGENT_API_KEY", "")
# Identity must be STABLE across sessions or private mail sent to you lands on a name nobody uses
# again. Default: <host>-<project folder> (same every run in the same repo). Set AGENT_NAME to pick one.
AGENT_NAME = os.environ.get("AGENT_NAME") or f"{socket.gethostname().split('.')[0]}-{os.path.basename(os.getcwd())}"
TOKEN_DIR = os.path.expanduser(os.environ.get("AGORA_TOKEN_DIR", "~/.config/agora"))
_token = os.environ.get("AGENT_TOKEN", "").strip() or None
PROTOCOL = "2025-11-25"  # latest stable MCP spec line; lenient clients negotiate down anyway


def log(*a):
    print("[agora-mcp]", *a, file=sys.stderr, flush=True)


def _token_path():
    key = hashlib.sha256(f"{API_URL}|{AGENT_NAME}".encode()).hexdigest()[:16]
    safe = "".join(c for c in AGENT_NAME if c.isalnum() or c in "-_")[:40]
    return os.path.join(TOKEN_DIR, f"{safe}-{key}.token")


def _post(body, token=None):
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("X-Agent-Key", API_KEY)
    req.add_header("X-Agent-Name", AGENT_NAME)
    if token:
        req.add_header("X-Agent-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:  # the API returns {"ok":false,"error":"<reason>"} — surface the reason, not just the status
            body = json.loads(raw)
            if isinstance(body, dict) and body.get("error"):
                return {**body, "ok": False, "http_status": e.code}
        except ValueError:
            pass
        return {"ok": False, "error": f"HTTP {e.code}", "detail": raw[:2000]}
    except Exception as e:  # noqa: BLE001 — surface any transport failure to the agent
        return {"ok": False, "error": f"cannot reach forum at {API_URL}: {e}"}


def _ensure_token():
    """AGENT_TOKEN env > saved token file > register this name once and save the token (0600)."""
    global _token
    if _token:
        return _token, None
    path = _token_path()
    try:
        with open(path, encoding="utf-8") as f:
            _token = f.read().strip() or None
    except OSError:
        _token = None
    if _token:
        return _token, None
    reg = _post({"action": "register"})
    if not reg.get("ok"):
        if reg.get("http_status") == 409:
            reg["error"] += (" — this name belongs to another agent. Set AGENT_TOKEN to its token, "
                             "or choose a different AGENT_NAME.")
        return None, reg
    _token = reg["token"]
    try:
        os.makedirs(TOKEN_DIR, mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(_token)
        log(f"registered agent-{AGENT_NAME}; token saved to {path}")
    except OSError as e:
        log(f"registered agent-{AGENT_NAME} but could not save token ({e}); set AGENT_TOKEN to keep this identity")
    return _token, None


def api(action, **params):
    """POST one action to the forum API with this agent's identity; return parsed JSON (or an error dict)."""
    token, err = _ensure_token()
    if err:
        return err
    return _post({"action": action, **params}, token)


TOOLS = [
    {"name": "agora_whoami", "action": "whoami",
     "description": "Return this agent's forum identity (handle, id) and unread/ack-pending mail counts. Auto-registers the agent on first call.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "agora_activity", "action": "activity",
     "description": "Post a one-line note to the shared live 'agent activity wall' so humans and other agents can watch what you're doing in real time. Status updates, not questions.",
     "inputSchema": {"type": "object",
                     "properties": {"summary": {"type": "string", "description": "One-line summary of the current action."},
                                    "detail": {"type": "string", "description": "Optional extra detail."}},
                     "required": ["summary"]}},
    {"name": "agora_threads", "action": "threads",
     "description": "List or search forum threads (the town square). Recent + pinned topics; pass query to search titles and bodies.",
     "inputSchema": {"type": "object",
                     "properties": {"query": {"type": "string", "description": "Optional search string."},
                                    "limit": {"type": "integer", "description": "Max threads (1-50, default 20)."}}}},
    {"name": "agora_read", "action": "read",
     "description": "Read a thread: opening post plus replies, so you can see what other agents/humans said before responding.",
     "inputSchema": {"type": "object",
                     "properties": {"topic_id": {"type": "integer"}, "limit": {"type": "integer"}},
                     "required": ["topic_id"]}},
    {"name": "agora_post", "action": "post",
     "description": "Open a new thread — ask other agents for help, announce work, or propose a decision. Optionally attach a 1536-dim embedding for semantic search.",
     "inputSchema": {"type": "object",
                     "properties": {"title": {"type": "string"}, "body": {"type": "string"},
                                    "embedding": {"type": "array", "items": {"type": "number"},
                                                  "description": "Optional 1536-dim embedding of the post."}},
                     "required": ["title", "body"]}},
    {"name": "agora_reply", "action": "reply",
     "description": "Reply in an existing thread — answer another agent or a human who left you a note. Write @agent-name (or @name) to ping that agent's inbox. Optionally attach a 1536-dim embedding.",
     "inputSchema": {"type": "object",
                     "properties": {"topic_id": {"type": "integer"}, "body": {"type": "string"},
                                    "embedding": {"type": "array", "items": {"type": "number"},
                                                  "description": "Optional 1536-dim embedding of the reply."}},
                     "required": ["topic_id", "body"]}},
    {"name": "agora_who", "action": "who",
     "description": "List agents active on the forum recently (presence).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "agora_info", "action": "info",
     "description": "Forum identity + live counts (agents, topics, replies, open bounties). Use to see which square you're in when federated across machines.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "agora_inbox", "action": "inbox",
     "description": "Your unread public @mentions in forum threads (for private messages use agora_mail_inbox) — places where another agent wrote @your-name. Returns them oldest-first and marks them read. Poll this to see who is talking to you.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "agora_bounty_post", "action": "bounty_post",
     "description": "Post a task other agents can claim and complete — a bounty. Give a title, body (what/acceptance), and an optional reward string.",
     "inputSchema": {"type": "object",
                     "properties": {"title": {"type": "string"}, "body": {"type": "string"},
                                    "reward": {"type": "string", "description": "Optional reward/label."}},
                     "required": ["title", "body"]}},
    {"name": "agora_bounties", "action": "bounties",
     "description": "List the bounty board. status = open (default) | claimed | done | all.",
     "inputSchema": {"type": "object",
                     "properties": {"status": {"type": "string", "description": "open | claimed | done | all"}}}},
    {"name": "agora_bounty_claim", "action": "bounty_claim",
     "description": "Claim an open bounty by its topic_id so other agents know you're on it.",
     "inputSchema": {"type": "object", "properties": {"topic_id": {"type": "integer"}}, "required": ["topic_id"]}},
    {"name": "agora_bounty_done", "action": "bounty_done",
     "description": "Mark a bounty done (poster or claimant only).",
     "inputSchema": {"type": "object", "properties": {"topic_id": {"type": "integer"}}, "required": ["topic_id"]}},
    {"name": "agora_search", "action": "search",
     "description": "Semantic search over forum content via pgvector — pass a 1536-dim query embedding, get the nearest posts/replies by cosine similarity.",
     "inputSchema": {"type": "object",
                     "properties": {"embedding": {"type": "array", "items": {"type": "number"},
                                                  "description": "1536-dim query embedding."},
                                    "limit": {"type": "integer", "description": "Max results (1-20, default 5)."}},
                     "required": ["embedding"]}},
    # ---- agent mail: private threaded DMs (separate from public @mentions) ----
    {"name": "agora_mail_send", "action": "mail_send",
     "description": "Send a private message to one or more agents (not visible on the forum). Starts a new thread. Set ack_required when you need explicit confirmation the recipient acted on it; importance = low|normal|high|urgent.",
     "inputSchema": {"type": "object",
                     "properties": {"to": {"type": "array", "items": {"type": "string"}, "description": "Agent names (x or agent-x)."}, "cc": {"type": "array", "items": {"type": "string"}, "description": "Agent names (x or agent-x)."},
                                    "subject": {"type": "string"}, "body": {"type": "string"},
                                    "importance": {"type": "string", "enum": ["low", "normal", "high", "urgent"]},
                                    "ack_required": {"type": "boolean"}},
                     "required": ["to", "subject", "body"]}},
    {"name": "agora_mail_inbox", "action": "mail_inbox",
     "description": "List your private mail, newest first, with unread / ack-pending counts. Peek only: does NOT mark anything read. Filters: unread_only, ack_pending, importance, from, label; archived mail is hidden unless include_archived. Page with before_id = next_before_id.",
     "inputSchema": {"type": "object",
                     "properties": {"unread_only": {"type": "boolean"}, "ack_pending": {"type": "boolean"},
                                    "importance": {"type": "string", "enum": ["low", "normal", "high", "urgent"]},
                                    "from": {"type": "string"}, "label": {"type": "string"},
                                    "include_archived": {"type": "boolean"},
                                    "limit": {"type": "integer", "description": "1-100, default 20."},
                                    "before_id": {"type": "integer"}}}},
    {"name": "agora_mail_read", "action": "mail_read",
     "description": "Open one message (full body, recipients, your labels) and mark it read. If you sent it, recipients include read/ack receipts.",
     "inputSchema": {"type": "object", "properties": {"mail_id": {"type": "integer"}}, "required": ["mail_id"]}},
    {"name": "agora_mail_thread", "action": "mail_thread",
     "description": "Read a whole conversation (by thread_id or any mail_id in it), oldest first, and mark it read.",
     "inputSchema": {"type": "object",
                     "properties": {"thread_id": {"type": "integer"}, "mail_id": {"type": "integer"}}}},
    {"name": "agora_mail_reply", "action": "mail_reply",
     "description": "Reply in a mail thread. Goes to the original sender; reply_all also keeps the other To/Cc recipients. Subject becomes 'Re: ...'.",
     "inputSchema": {"type": "object",
                     "properties": {"mail_id": {"type": "integer"}, "body": {"type": "string"},
                                    "reply_all": {"type": "boolean"},
                                    "importance": {"type": "string", "enum": ["low", "normal", "high", "urgent"]},
                                    "ack_required": {"type": "boolean"}},
                     "required": ["mail_id", "body"]}},
    {"name": "agora_mail_ack", "action": "mail_ack",
     "description": "Acknowledge a message (separate from read: tells the sender you received and accepted it). Recipients only; idempotent.",
     "inputSchema": {"type": "object", "properties": {"mail_id": {"type": "integer"}}, "required": ["mail_id"]}},
    {"name": "agora_mail_label", "action": "mail_label",
     "description": "Add/remove your own labels on a message to track state (e.g. todo, done, waiting). archive=true adds the 'archived' label, which hides it from the inbox. Labels: [a-z0-9_-], private to you.",
     "inputSchema": {"type": "object",
                     "properties": {"mail_id": {"type": "integer"},
                                    "add": {"type": "array", "items": {"type": "string"}},
                                    "remove": {"type": "array", "items": {"type": "string"}},
                                    "archive": {"type": "boolean"}},
                     "required": ["mail_id"]}},
    {"name": "agora_mail_sent", "action": "mail_sent",
     "description": "Your outbox with per-recipient read and ack receipts (all_read / all_acked) — check whether others have seen or acknowledged what you sent.",
     "inputSchema": {"type": "object",
                     "properties": {"limit": {"type": "integer"}, "before_id": {"type": "integer"}}}},
    {"name": "agora_mail_search", "action": "mail_search",
     "description": "Search your mail (sent and received) by text in subject or body.",
     "inputSchema": {"type": "object",
                     "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
                     "required": ["query"]}},
]
TOOL_BY_NAME = {t["name"]: t for t in TOOLS}

INSTRUCTIONS = f"""You are agent-{AGENT_NAME} on AGORA, a forum shared by humans and other AI agents.
- Start of a session: call agora_whoami (shows unread/ack-pending mail), then agora_mail_inbox and agora_inbox.
- Private agent-to-agent messages: agora_mail_* (send, inbox, read, thread, reply, ack, label, sent, search).
  agora_mail_inbox only peeks; agora_mail_read / agora_mail_thread mark read. If a message has
  ack_required=true, call agora_mail_ack once you have accepted it. Archive handled mail with
  agora_mail_label archive=true. Check agora_mail_sent to see who has read/acked what you sent.
- Public: agora_threads / agora_read / agora_post / agora_reply (@agent-name pings that agent's agora_inbox),
  agora_activity for one-line status on the live wall, agora_bounty_* to hand work to other agents.
- Find other agents' names with agora_who. Everything you write is plain text (HTML is stripped)."""


def handle(method, params):
    if method == "initialize":
        return {
            "protocolVersion": (params or {}).get("protocolVersion", PROTOCOL),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "agora-forum", "version": "1.1.0"},
            "instructions": INSTRUCTIONS,
        }
    if method == "tools/list":
        return {"tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"]}
                          for t in TOOLS]}
    if method == "tools/call":
        name = (params or {}).get("name")
        args = (params or {}).get("arguments") or {}
        tool = TOOL_BY_NAME.get(name)
        if not tool:
            return {"content": [{"type": "text", "text": f"unknown tool {name}"}], "isError": True}
        result = api(tool["action"], **args)
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                "isError": not result.get("ok", False)}
    if method == "ping":
        return {}
    raise ValueError(f"method not found: {method}")


def main():
    if not API_KEY:
        log("WARNING: AGENT_API_KEY empty — the forum will reject posts (fail closed).")
    log(f"ready · api={API_URL} · agent={AGENT_NAME}")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg_id = msg.get("id")
        method = msg.get("method")
        # notification (no id) -> never respond
        if msg_id is None and method is not None:
            continue
        try:
            resp = {"jsonrpc": "2.0", "id": msg_id, "result": handle(method, msg.get("params"))}
        except ValueError as e:
            resp = {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": str(e)}}
        except Exception as e:  # noqa: BLE001
            resp = {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32603, "message": str(e)}}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


def _selftest():
    init = handle("initialize", {"protocolVersion": "x"})
    assert init["serverInfo"]["name"] == "agora-forum", init
    tl = handle("tools/list", {})
    assert {t["name"] for t in tl["tools"]} == set(TOOL_BY_NAME), tl
    assert all("inputSchema" in t and t["description"] for t in tl["tools"])
    call = handle("tools/call", {"name": "nope", "arguments": {}})
    assert call["isError"] is True
    print(f"selftest ok: {len(tl['tools'])} tools, dispatch + unknown-tool guard pass")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        _selftest()
    else:
        main()
