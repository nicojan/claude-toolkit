---
name: verify
description: >-
  Use for the verification loop on work that is already written: running the test suite, fixing failing tests, resolving build or compile errors, clearing lint and type-check failures, and chasing a red CI run to green. Use it when the code exists and the job is to make the checks pass. Designing or writing the feature belongs to another step.
when_to_use: Triggered by "run the tests", "the build is broken", "fix the lint errors", "why is CI failing", "make it compile", "check that it still passes", "the tests are failing", "make the failing tests pass", "get this green", "get the test suite green", "is it still passing", "typecheck this".
model: sonnet
effort: medium
---

# Verify (mid verification tier)

This skill exists to run the check-and-fix loop on a mid-tier model. When the user types `/model-routing:verify`, its frontmatter runs the rest of this turn on **sonnet at `medium` effort**. When Claude picks the skill on its own, it runs on the session's current model.

Work the loop: run the check, read the actual output, fix the cause, re-run. Never claim something passes without having run it and seen the output. Evidence comes before assertions.

Fix the implementation, not the test, unless the test is genuinely wrong. If you change a test to make it pass, say so explicitly and explain why the test was wrong.

Report faithfully. If some checks still fail, say which and paste the output. A partial green is not a green.

## Escape hatch

You may be running on a downshifted model. If the failure turns out to be a genuine bug requiring real diagnosis (a race condition, a subtle logic error, a failure you can't reproduce, or anything where you'd be guessing at fixes rather than following evidence), **stop and say so**, and invoke `superpowers:systematic-debugging` if available, on a stronger tier, instead of iterating blind. Repeatedly trying fixes to see what sticks is the signal that you've left this tier's competence.
