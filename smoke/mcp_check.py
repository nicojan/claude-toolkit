#!/usr/bin/env python3
"""Spawn an installed plugin's stdio MCP server and call its check tool once, no model involved.

Usage: mcp_check.py <plugin-root> <server-name> <tool-name> [timeout-seconds]

Reads <plugin-root>/.mcp.json (either {"mcpServers": {...}} or a flat {name: {...}} map),
starts the named server, speaks newline-delimited JSON-RPC (initialize, notifications/initialized,
tools/list, tools/call) and prints PASS or a reason. Exit 0 only when the tool result contains
"prohibitions_clear".
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time

SAMPLE_TEXT = "The cat sat on the mat."


def load_server(root, name):
    with open(os.path.join(root, ".mcp.json"), encoding="utf-8") as handle:
        data = json.load(handle)
    servers = data.get("mcpServers", data)
    if name not in servers:
        raise KeyError("server %r not in .mcp.json (found %s)" % (name, sorted(servers)))
    return servers[name]


def expand(value, root):
    return value.replace("${CLAUDE_PLUGIN_ROOT}", root)


def start(spec, root):
    command = [expand(spec["command"], root)] + [expand(a, root) for a in spec.get("args", [])]
    env = dict(os.environ)
    env.update({k: expand(v, root) for k, v in spec.get("env", {}).items()})
    return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, env=env, cwd=root, text=True)


class Session:
    def __init__(self, proc, timeout):
        self.proc = proc
        self.deadline = time.monotonic() + timeout
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        self.next_id = 0

    def _pump(self):
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, message):
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params):
        self.next_id += 1
        wanted = self.next_id
        self.send({"jsonrpc": "2.0", "id": wanted, "method": method, "params": params})
        while True:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("timed out waiting for %s" % method)
            try:
                line = self.lines.get(timeout=remaining)
            except queue.Empty:
                raise TimeoutError("timed out waiting for %s" % method)
            if line is None:
                raise EOFError("server closed the connection during %s" % method)
            try:
                reply = json.loads(line)
            except ValueError:
                continue
            if reply.get("id") == wanted:
                if "error" in reply:
                    raise RuntimeError("%s returned error: %s" % (method, reply["error"]))
                return reply.get("result", {})


def run(root, server, tool, timeout):
    proc = start(load_server(root, server), root)
    try:
        session = Session(proc, timeout)
        session.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                       "clientInfo": {"name": "toolkit-smoke", "version": "0"}})
        session.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        names = [t.get("name") for t in session.request("tools/list", {}).get("tools", [])]
        if tool not in names:
            return "tool %r not in tools/list %s" % (tool, names)
        result = session.request("tools/call", {"name": tool, "arguments": {"params": {"text": SAMPLE_TEXT}}})
        if "prohibitions_clear" not in json.dumps(result):
            return "result has no prohibitions_clear: %s" % json.dumps(result)[:200]
        return None
    finally:
        proc.kill()


def main(argv):
    if len(argv) < 4:
        print("usage: mcp_check.py <plugin-root> <server-name> <tool-name> [timeout]", file=sys.stderr)
        return 2
    timeout = float(argv[4]) if len(argv) > 4 else 60.0
    try:
        problem = run(argv[1], argv[2], argv[3], timeout)
    except Exception as exc:  # report any failure as a reason, never a traceback
        problem = "%s: %s" % (type(exc).__name__, exc)
    if problem:
        print(problem)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
