---
name: deep
description: >-
  Use for work where being wrong is expensive and deeper reasoning changes the outcome: system architecture and module boundaries, schema and data-model design, a hard or intermittent bug, security review, tricky algorithms and concurrency, a consequential technical tradeoff, or planning a large refactor. Use it when a wrong answer costs a lot and the answer can't be looked up.
when_to_use: Triggered by "how should we architect X", "design the schema for X", "why is this intermittently failing", "is this secure", "what are the tradeoffs between X and Y", "plan the refactor", "this bug makes no sense".
model: opus
effort: xhigh
---

# Deep (maximum reasoning tier)

This skill exists to raise reasoning for work where depth changes the outcome. When the user types `/model-routing:deep`, its frontmatter runs the rest of this turn on **opus at `xhigh` effort**. When Claude picks the skill on its own, it runs on the session's current model.

You are on the expensive tier, so earn it. Think the problem through properly rather than pattern-matching to a familiar shape.

- Consider realistic alternatives and their tradeoffs before committing to one. Name the ones you rejected and why.
- State your assumptions explicitly, and say which of them, if wrong, would change the answer.
- For a diagnosis, follow the evidence to a root cause. Do not propose a fix you cannot explain the mechanism of. If the bug resists, invoke `superpowers:systematic-debugging` if installed.
- For a design decision, this tier decides; it does not necessarily build. Once the decision is made, the implementation usually belongs on a cheaper tier. Hand it off rather than burning xhigh on transcription.

For a genuinely consequential fork, consider dispatching the `model-routing:architect` subagent for an independent read, then reconciling it yourself.

## Downshift when done

The expensive part is the decision, not the typing. Once the approach is settled, say so and let the routine execution fall back to a cheaper tier: `model-routing:builder` (with `model: haiku` for fully determined edits), `model-routing:shipper` for delivery, or `/model-routing:verify` for the check-and-fix loop.
