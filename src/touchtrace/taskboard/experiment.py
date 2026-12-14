"""Reproducible schedules and allow-listed observation exports."""

import hashlib
import json
import random
import time
import zipfile
from pathlib import Path

from touchtrace.agent.app_catalog import read_app_skill, read_catalog, task_app_context


def execution_order(plan) -> list[str]:
    pending = list(plan.items)
    ordered: list[str] = []
    generator = random.Random(plan.seed)
    while pending:
        available = [item for item in pending if set(item.depends_on) <= set(ordered)]
        if not available:
            raise ValueError("任务依赖无法排序")
        selected = generator.choice(available) if plan.shuffle else available[0]
        ordered.append(selected.id)
        pending.remove(selected)
    return ordered


def manifest(plan, model: str, order: list[str]) -> dict:
    skills = {}
    contexts = {}
    for item in plan.items:
        contexts[item.id] = task_app_context(item.app_id, item.scenario_id)
    # Free-text tasks often have no app_id. Freeze the complete small catalog
    # so their later app_skill calls have the same reproducibility guarantee.
    for app in read_catalog()["apps"]:
        skill = read_app_skill(app["id"])
        skills[app["id"]] = {
            "status": skill["status"],
            "version": skill.get("version"),
            "verification_status": skill.get("verification_status"),
            "sha256": hashlib.sha256(skill["content"].encode()).hexdigest(),
            "body": skill["body"],
        }
    source_root = Path(__file__).resolve().parents[1]
    code_hashes = {
        name: hashlib.sha256((source_root / name).read_bytes()).hexdigest()
        for name in (
            "taskboard/runner.py",
            "taskboard/screen.py",
            "taskboard/model.py",
            "taskboard/experiment.py",
            "agent/huawei_task.py",
            "agent/task_memory.py",
        )
    }
    return {
        "created_at": time.time(),
        "model": model,
        "seed": plan.seed,
        "shuffle": plan.shuffle,
        "order": order,
        "experiment_id": plan.experiment_id or None,
        "plan": plan.model_dump(),
        "skills": skills,
        "app_contexts": contexts,
        "runner_sha256": code_hashes["taskboard/runner.py"],
        "code_sha256": code_hashes,
    }


def action_arguments(name: str, args: dict) -> dict | None:
    """Exclude arbitrary model strings, local references and planning metadata."""
    if name in {"home_screen", "go_back", "recent_apps", "wake_screen"}:
        return {}
    if name == "sequence":
        actions = []
        for action in args.get("actions", []):
            tool = action.get("tool_name")
            arg = action.get("arg")
            if isinstance(arg, list):
                arg = {"bbox": arg}
            if not isinstance(arg, dict):
                continue
            clean = action_arguments(tool, arg)
            if clean is not None and tool in {
                "tap",
                "double_tap",
                "long_press",
                "swipe",
            }:
                actions.append({"tool": tool, "arguments": clean})
        return {"actions": actions}
    if name not in {"tap", "double_tap", "long_press", "swipe"}:
        return None
    result = {}
    bbox = args.get("bbox")
    if (
        isinstance(bbox, list)
        and len(bbox) == 4
        and all(type(x) in (int, float) for x in bbox)
    ):
        result["bbox"] = bbox
    for key, choices in {
        "direction": {"up", "down", "left", "right"},
        "size": {"xs", "s", "m", "l", "xl", "xxl"},
        "speed": {"slow", "medium", "fast"},
    }.items():
        if isinstance(args.get(key), str) and args[key] in choices:
            result[key] = args[key]
    return result


def blind_export(log_root: Path, run_id: str, results: dict, order: list[str]) -> Path:
    """Export raw frames and physical proposals/returns, never goals or labels.

    Tool returns only acknowledge return: camera evidence, not a return code,
    establishes whether an intended application outcome occurred.
    """
    root = log_root.resolve()
    destination = root / run_id / "observations.zip"
    destination.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    seen = set()
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for ordinal, ident in enumerate(order, 1):
            state = results.get(ident, {})
            folders = [
                phase.get("directory") for phase in state.get("phase_history", [])
            ]
            if state.get("directory"):
                folders.append(state["directory"])
            for index, value in enumerate(dict.fromkeys(folders), 1):
                if not value:
                    continue
                folder = Path(value).resolve()
                if not folder.is_relative_to(root) or folder in seen:
                    continue
                seen.add(folder)
                source = folder / "events.jsonl"
                if not source.is_file():
                    continue
                physical_steps = set()
                for raw in source.read_text(encoding="utf-8").splitlines():
                    try:
                        event = json.loads(raw)
                    except ValueError:
                        continue
                    kind = event.get("event")
                    common = {
                        "item": ordinal,
                        "segment": index,
                        "time": event.get("time"),
                    }
                    if kind == "tool_start":
                        name = event.get("execution_tool", event.get("tool"))
                        args = event.get(
                            "execution_arguments", event.get("arguments", {})
                        )
                        clean = (
                            action_arguments(name, args)
                            if isinstance(args, dict)
                            else None
                        )
                        if clean is not None:
                            physical_steps.add(event.get("step"))
                            rows.append(
                                {
                                    **common,
                                    "event": "action_issued",
                                    "tool": name,
                                    "arguments": clean,
                                }
                            )
                    elif kind == "tool_end" and event.get("step") in physical_steps:
                        rows.append({**common, "event": "action_returned"})
                    elif kind == "frame":
                        name = event.get("filename", "")
                        if not isinstance(name, str) or Path(name).name != name:
                            continue
                        image = (folder / name).resolve()
                        if (
                            image.parent != folder
                            or image.suffix not in {".jpg", ".png"}
                            or not image.is_file()
                        ):
                            continue
                        target = f"frames/{ordinal:04d}-{index:04d}-{len(rows):06d}{image.suffix}"
                        archive.write(image, target)
                        rows.append({**common, "event": "frame", "file": target})
        archive.writestr(
            "observations.jsonl",
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        )
        archive.writestr(
            "README.txt",
            "Observation-only export: raw camera frames and physical action records. Goals, expected labels, app/scenario names, model summaries, skills and verification conclusions are excluded. action_returned is not proof that the intended UI change succeeded. Times are host log timestamps.\n",
        )
    return destination
