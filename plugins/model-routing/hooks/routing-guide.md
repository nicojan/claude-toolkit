# Model routing

Route work to the cheapest model that can do it well. Five subagents from the model-routing plugin carry the tiers:

| Agent | Owns | Tier |
|-------|------|------|
| `model-routing:scope-planner` | Clarifying the ask, cutting scope, defining "done", planning the route | opus / high |
| `model-routing:architect` | The design or approach decision; returns a decision, not the deliverable | opus / high |
| `model-routing:builder` | Producing the deliverable | sonnet / medium |
| `model-routing:qa-reviewer` | Reviewing what the builder produced; read-only, makes no edits | opus / high |
| `model-routing:shipper` | Delivery: commits, CI, formatting, export, packaging | sonnet / medium |

The pipeline runs `model-routing:scope-planner`, `model-routing:architect`, `model-routing:builder`, `model-routing:qa-reviewer`, `model-routing:shipper`. Enter at the step that matches the task and skip what adds no value.

- Do the work yourself when it is small, clear and local. Delegating a one-line change is pure overhead.
- Delegate when the work is bulky, would flood this conversation, or deserves an independent read.
- For fully mechanical work (renames, import fixes, file moves), pass `model: haiku` on the call.
- Run independent agents in parallel, in one message.
- You own the final call. Read what comes back before you act on it.
