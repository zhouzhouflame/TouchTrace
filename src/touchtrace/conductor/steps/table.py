"""The executors, as the walk receives them — `STEPS` is the one table
`drive/build.py` hands every `Program`; the walk (`walk/surface.py`)
declares its shape and never imports an executor itself.
"""

from touchtrace.conductor.spec.model import (
    AgentNode,
    AskNode,
    DoNode,
    SelectNode,
    TellNode,
)
from touchtrace.conductor.steps.agent import AgentStep
from touchtrace.conductor.steps.ask import AskStep
from touchtrace.conductor.steps.close import CloseStep
from touchtrace.conductor.steps.do import DoStep
from touchtrace.conductor.steps.select import SelectStep
from touchtrace.conductor.steps.tell import TellStep
from touchtrace.conductor.walk.surface import Steps

# `Node` is a closed union; every kind has its executor here.
STEPS = Steps(
    for_node={
        DoNode: DoStep,
        AgentNode: AgentStep,
        AskNode: AskStep,
        TellNode: TellStep,
        SelectNode: SelectStep,
    },
    close=CloseStep,
)
