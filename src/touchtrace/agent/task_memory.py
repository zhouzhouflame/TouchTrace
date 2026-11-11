"""Bounded item memory and evidence bookkeeping for the camera task runner.

Recorded execution and model interpretations remain separate. No state in this
module is promoted to a cross-experiment skill or treated as current UI truth.
"""

from __future__ import annotations

import copy
import json
import re
import time
from dataclasses import dataclass, field

from touchtrace.common.verdict import parse
from touchtrace.contract.dto import AssistantMessage, TextBlock, UserMessage

PROGRESS_TOOL = {
    "name": "update_progress",
    "description": (
        "Save this item's progress before a phase transition or after a meaningful "
        "result. This records your interpretation, not independently verified truth. "
        "Replace the full short lists; preserve earlier successful substeps. "
        "References are attached by the runner. Does not operate the phone."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "completed_steps": {
                "type": "array",
                "items": {"type": "string"},
                "maxItems": 20,
            },
            "remaining_steps": {
                "type": "array",
                "items": {"type": "string"},
                "maxItems": 20,
            },
            "current_state": {"type": "string", "maxLength": 1200},
            "facts": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
        },
        "required": ["completed_steps", "remaining_steps", "current_state", "facts"],
        "additionalProperties": False,
    },
}


def bounded_copy(value: dict | None, *, maximum: int = 24000) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("memory and shared state must be JSON objects")
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if len(encoded) > maximum:
        raise ValueError(f"memory/state exceeds {maximum} characters")
    return json.loads(encoded)


@dataclass
class ItemMemory:
    state: dict
    metrics: dict = field(
        default_factory=lambda: {
            "model_calls": 0,
            "verification_calls": 0,
            "tool_calls": 0,
            "progress_updates": 0,
            "physical_calls": 0,
            "attempted_gestures": 0,
            "acknowledged_gestures": 0,
            "uncertain_gestures": 0,
            "attempted_contacts": 0,
            "context_compactions": 0,
        }
    )
    started: float = field(default_factory=time.monotonic)

    @classmethod
    def create(cls, prior: dict | None, run_context: dict | None):
        state = bounded_copy(prior, maximum=64000)
        state.setdefault("version", 1)
        state.setdefault("completed_steps", [])
        state.setdefault("remaining_steps", [])
        state.setdefault("facts", [])
        state.setdefault("current_state", "")
        state.setdefault("action_journal", [])
        state.setdefault("failures", [])
        for key in (
            "completed_steps",
            "remaining_steps",
            "facts",
            "action_journal",
            "failures",
        ):
            if not isinstance(state[key], list):
                raise ValueError(f"memory.{key} must be an array")
        state["run_context"] = bounded_copy(run_context, maximum=4000)
        state["restored_state_needs_revalidation"] = bool(prior)
        state["updated_at"] = time.time()
        return cls(state)

    def snapshot(self):
        return copy.deepcopy(self.state)

    def observe(self, reference: str, timestamp: float):
        self.state["last_observation"] = {
            "reference": reference,
            "time": timestamp,
            "source": "camera",
        }
        self.state["updated_at"] = timestamp

    def update(self, arguments: dict):
        if len(json.dumps(arguments, ensure_ascii=False)) > 6000:
            raise ValueError("progress update exceeds 6000 characters")
        for key in ("completed_steps", "remaining_steps", "facts"):
            if any(len(item) > 400 for item in arguments[key]):
                raise ValueError("progress entries must be at most 400 characters")
        self.state.update(copy.deepcopy(arguments))
        self.state["progress_source"] = "model_interpretation"
        self.state["progress_evidence"] = copy.deepcopy(
            self.state.get("last_observation")
        )
        self.state["updated_at"] = time.time()
        self.metrics["progress_updates"] += 1

    def fail(self, reason: str, *, tool: str | None = None):
        self.state["failures"].append(
            {
                "reason": reason[:1200],
                "tool": tool,
                "time": time.time(),
                "evidence": copy.deepcopy(self.state.get("last_observation")),
            }
        )
        self.state["failures"] = self.state["failures"][-8:]
        self.state["updated_at"] = time.time()

    def action(self, tool: str, arguments: dict, *, step: int):
        gestures = (
            [a["tool_name"] for a in arguments["actions"]]
            if tool == "sequence"
            else [tool]
        )
        count = len(gestures)
        self.metrics["physical_calls"] += 1
        self.metrics["attempted_gestures"] += count
        self.metrics["attempted_contacts"] += sum(
            2 if g == "double_tap" else 1 for g in gestures
        )
        row = {
            "step": step,
            "tool": tool,
            "gesture_count": count,
            "time": time.time(),
            "status": "issued_outcome_unknown",
            "source": "executor",
            "attempt": self.state["run_context"].get("attempt"),
            "before_observation": copy.deepcopy(self.state.get("last_observation")),
        }
        self.state["action_journal"].append(row)
        self.state["action_journal"] = self.state["action_journal"][-30:]
        return row

    def action_result(self, row: dict, text: str | None, failure: str | None = None):
        count = row["gesture_count"]
        if text is None:
            acknowledged = 0
        elif failure:
            match = re.match(r"^(\d+) \S+ FAIL", failure)
            acknowledged = min(count, int(match.group(1)) - 1) if match else 0
        else:
            acknowledged = count
        row.update(
            status="acknowledged" if acknowledged == count else "partial_or_unknown",
            acknowledged_gestures=acknowledged,
            visible_change=parse(text or ""),
            evidence=copy.deepcopy(self.state.get("last_observation")),
            # Windows wall-clock timestamps can tie. An old frame is never a
            # post-action observation merely because its timestamp equals the
            # issue time. The runner saves each new frame to a distinct file.
            has_post_action_observation=bool(self.state.get("last_observation"))
            and self.state["last_observation"] != row.get("before_observation"),
        )
        self.metrics["acknowledged_gestures"] += acknowledged
        self.metrics["uncertain_gestures"] += count - acknowledged
        self.state["updated_at"] = time.time()

    def finish_metrics(self):
        return {
            **self.metrics,
            "elapsed_seconds": round(time.monotonic() - self.started, 3),
            "gesture_accounting": "tool acknowledgements, not semantic success; double_tap is one gesture and two contacts",
        }


class NoChangeGuard:
    """Block a fourth same-target press only after explicit no-change verdicts.

    Swipes and batches do not supply per-action change evidence, so they never
    accumulate misses. Batches still cannot bypass an exhausted press target.
    """

    def __init__(self):
        self.misses: dict[tuple, int] = {}

    @staticmethod
    def targets(tool, arguments):
        if tool == "sequence":
            return [
                target
                for action in arguments["actions"]
                for target in NoChangeGuard.targets(
                    action["tool_name"], {"bbox": action["arg"]}
                )
            ]
        if tool in {"tap", "double_tap", "long_press"}:
            bbox = arguments.get("bbox")
            if isinstance(bbox, dict):
                bbox = bbox.get("bbox")
            if isinstance(bbox, list) and len(bbox) == 4:
                return [
                    (
                        "press",
                        round((bbox[0] + bbox[2]) / 2, 2),
                        round((bbox[1] + bbox[3]) / 2, 2),
                    )
                ]
        if tool in {"home_screen", "go_back", "recent_apps"}:
            return [(tool,)]
        return []

    def blocked(self, tool, arguments):
        return any(
            self.misses.get(key, 0) >= 3 for key in self.targets(tool, arguments)
        )

    def record(self, tool, arguments, text):
        if tool == "sequence":
            return ""
        changed = parse(text)
        for key in self.targets(tool, arguments):
            if changed is True:
                self.misses.pop(key, None)
            elif changed is False:
                self.misses[key] = self.misses.get(key, 0) + 1
                if self.misses[key] >= 2:
                    return "Repeated press produced no visible change. Inspect a fresh view and choose another grounded target or report blocked; do not repeat this press."
        return ""


def context_size_estimate(history) -> int:
    """Conservative fallback when a provider omits usage; not billed token count."""
    total = 0
    for message in history:
        content = message.content
        if isinstance(content, str):
            total += len(content)
        else:
            total += sum(
                len(b.text) if isinstance(b, TextBlock) else 2000 for b in content
            )
        if isinstance(message, AssistantMessage):
            total += len(
                json.dumps(
                    [c.arguments for c in message.tool_calls], ensure_ascii=False
                )
            )
    return total


def compact_history(history, memory: dict, *, prompt_tokens: int, budget: int):
    """Retain goal, structured state and complete recent request/result groups."""
    measured = prompt_tokens > 0
    size = prompt_tokens if measured else context_size_estimate(history)
    if size < budget:
        return None
    starts = [
        i for i, m in enumerate(history) if i >= 3 and isinstance(m, AssistantMessage)
    ]
    if len(starts) <= 4:
        return None
    cut = starts[-4]
    folded = history[3:cut]
    excerpts = []
    for message in folded:
        if isinstance(message, AssistantMessage):
            if message.content:
                excerpts.append("model note (unverified): " + message.content[:350])
            for call in message.tool_calls:
                excerpts.append(
                    "proposed "
                    + call.name
                    + " "
                    + json.dumps(call.arguments, ensure_ascii=False)[:500]
                )
    digest = "\n".join(excerpts[-12:])
    history[2] = UserMessage(
        "ITEM MEMORY (current working state; includes this invocation's updates, not the frozen baseline; revalidate UI; model interpretations are not verified facts):\n"
        + json.dumps(memory, ensure_ascii=False)
        + "\nEarlier context excerpt (full original trace is retained on disk):\n"
        + digest
    )
    del history[3:cut]
    return {
        "removed_messages": len(folded),
        "trigger_size": size,
        "trigger_source": "provider_prompt_tokens"
        if measured
        else "conservative_character_estimate",
    }
