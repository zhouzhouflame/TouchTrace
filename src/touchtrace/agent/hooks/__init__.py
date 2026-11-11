"""Built-in TouchTrace runtime hooks.

Every module in this package is auto-imported by `Runtime.start()` via
`touchtrace.agent.runtime.hook.load_hooks()`. To add a new hook, create a new
`.py` file here that uses `@register` from `touchtrace.agent.runtime.hook` —
no other wiring required.
"""
