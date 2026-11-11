"""Engine — provider-agnostic tool-use loop with local tools and turn plugins.

Submodules import lazily — there's no eager re-export of `engine.run`
because an eager one once triggered a cycle with the provider package
(before the message shapes moved to `touchtrace.contract.dto`). Callers
should `from touchtrace.agent.engine.engine import run` directly.
"""
