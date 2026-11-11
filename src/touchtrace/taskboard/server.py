"""Loopback HTTP interface; viewing the page never starts a phone action."""

import json
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.routing import Route

from touchtrace.agent.app_catalog import read_app_skill, read_catalog
from touchtrace.common.config import model_ref_with_source
from touchtrace.common.text import read_text
from touchtrace.port.locks import FileLockBusy
from touchtrace.taskboard.chat import InstructionChat
from touchtrace.taskboard.model import Checklist
from touchtrace.taskboard.runner import BoardBusy, ChecklistRunner
from touchtrace.taskboard.skill_tasks import read_skill_tasks


class LocalOrigin(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        origin = request.headers.get("origin")
        if (
            origin is not None and origin != str(request.base_url).rstrip("/")
        ) or request.headers.get("sec-fetch-site", "none") not in {
            "none",
            "same-origin",
        }:
            return JSONResponse({"error": "cross-origin request"}, status_code=403)
        return await call_next(request)


def build_app(board: ChecklistRunner | None = None) -> Starlette:
    board = board or ChecklistRunner()
    chat = InstructionChat(board)
    cached: dict = {"checked_at": 0.0, "hardware": {"ready": False, "connected": False}}

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            await chat.close()
            await board.close()

    async def page(request: Request):
        return HTMLResponse(
            read_text(Path(__file__).with_name("taskboard.html")),
            headers={"Cache-Control": "no-store"},
        )

    async def apps(request: Request):
        return JSONResponse(read_catalog(), headers={"Cache-Control": "no-store"})

    async def chat_script(request: Request):
        return FileResponse(
            Path(__file__).with_name("instruction-chat.js"),
            media_type="text/javascript",
            headers={"Cache-Control": "no-store"},
        )

    async def app_skill(request: Request):
        try:
            return JSONResponse(
                read_app_skill(request.path_params["app_id"]),
                headers={"Cache-Control": "no-store"},
            )
        except ValueError as error:
            return JSONResponse({"error": str(error)}, status_code=404)

    async def skill_tasks(request: Request):
        try:
            value = read_skill_tasks()
            return JSONResponse(value, headers={"Cache-Control": "no-store"})
        except ValidationError as error:
            detail = error.errors(include_input=False, include_context=False)[0]
            return JSONResponse(
                {"error": f"{' / '.join(map(str, detail['loc']))}: {detail['msg']}"},
                status_code=400,
            )
        except (OSError, ValueError) as error:
            return JSONResponse({"error": str(error)}, status_code=400)

    async def state(request: Request):
        if time.monotonic() - cached["checked_at"] > 3:
            cached["checked_at"] = time.monotonic()
            try:
                base, model = board.resolve_connection()
                async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                    response = await client.get(base.rstrip("/") + "/api/status")
                    response.raise_for_status()
                    hardware = response.json()
                capability = hardware.get("phone_capabilities", {})
                cached["hardware"] = {
                    "connected": True,
                    "ready": hardware.get("ready") is True,
                    "calibrated": hardware.get("calibrated") is True,
                    "profile": capability.get("profile"),
                    "url": base,
                    "origin_pinned": hardware.get("origin_pinned") is True,
                }
                cached["model"] = model
            except (httpx.HTTPError, ValueError, RuntimeError) as error:
                cached["hardware"] = {
                    "connected": False,
                    "ready": False,
                    "message": str(error),
                }
                try:
                    cached["model"] = board.model or model_ref_with_source()[0]
                except RuntimeError:
                    cached["model"] = "尚未配置模型"
        snapshot = board.snapshot()
        snapshot["model"] = board.model or cached.get("model", "")
        return JSONResponse(
            {**snapshot, "hardware": cached["hardware"], "chat_active": chat.active},
            headers={"Cache-Control": "no-store"},
        )

    async def update(request: Request):
        try:
            plan = Checklist.model_validate(await request.json())
            board.update(plan)
            return JSONResponse({"ok": True, "plan": board.plan.model_dump()})
        except ValidationError as error:
            detail = error.errors(include_input=False, include_context=False)[0]
            return JSONResponse(
                {"error": f"{' / '.join(map(str, detail['loc']))}: {detail['msg']}"},
                status_code=400,
            )
        except BoardBusy as error:
            return JSONResponse({"error": str(error)}, status_code=409)
        except (ValueError, json.JSONDecodeError) as error:
            return JSONResponse({"error": str(error)}, status_code=400)

    async def control(request: Request):
        try:
            body = await request.json()
            if not isinstance(body, dict) or set(body) - {"action", "item_id"}:
                raise ValueError("操作参数需要是 JSON 对象。")
            action = body.get("action")
            if not isinstance(action, str):
                raise ValueError("操作名称需要是字符串。")
            if action == "start":
                if chat.active:
                    raise BoardBusy("指令测试正在执行，请先等待结束或停止。")
                await board.start()
            elif action == "pause":
                board.pause()
            elif action == "resume":
                board.resume()
            elif action == "stop":
                board.stop()
            elif action == "new_round":
                board.new_round()
            elif action in {"retry", "skip"}:
                ident = body.get("item_id")
                if not isinstance(ident, str):
                    raise ValueError("请选择任务。")
                board.change_item(ident, action)
            else:
                raise ValueError("未知的清单操作。")
            return JSONResponse({"ok": True, "status": board.status})
        except (BoardBusy, FileLockBusy) as error:
            return JSONResponse({"error": str(error)}, status_code=409)
        except (ValueError, RuntimeError) as error:
            return JSONResponse({"error": str(error)}, status_code=400)

    async def instruction_chat(request: Request):
        if request.method == "GET":
            return JSONResponse(chat.snapshot(), headers={"Cache-Control": "no-store"})
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("请输入指令参数。")
            action = body.get("action")
            if action == "send":
                await chat.start(body.get("task"), body.get("max_steps", 20))
            elif action == "new_round":
                if chat.active:
                    raise BoardBusy("请先停止当前指令，等待执行结束。")
                chat.new_round()
            elif action == "stop":
                chat.stop()
            else:
                raise ValueError("未知的指令测试操作。")
            return JSONResponse(chat.snapshot())
        except (BoardBusy, FileLockBusy) as error:
            return JSONResponse({"error": str(error)}, status_code=409)
        except (ValueError, RuntimeError, httpx.HTTPError) as error:
            return JSONResponse({"error": str(error)}, status_code=400)

    async def library(request: Request):
        try:
            identifier = request.path_params.get("identifier")
            method = request.method
            if method == "GET":
                value = (
                    {"entry": board.library.get(identifier).model_dump()}
                    if identifier
                    else {
                        "entries": board.library.list(),
                        "current_id": board.library_id,
                    }
                )
            elif method == "DELETE":
                board.delete_library(identifier)
                value = {"ok": True}
            elif request.url.path.endswith("/load"):
                value = {"ok": True, **board.load_library(identifier)}
            else:
                body = await request.json()
                allowed = {"name"} if method == "PATCH" else {"name", "plan"}
                if (
                    not isinstance(body, dict)
                    or set(body) != allowed
                    or not isinstance(body.get("name"), str)
                ):
                    raise ValueError("请提供清单名称与清单内容；重命名只需提供name。")
                if method == "PATCH":
                    entry = board.rename_library(identifier, body["name"])
                else:
                    plan = Checklist.model_validate(body["plan"])
                    entry = board.save_library(body["name"], plan, identifier)
                value = {"ok": True, "entry": entry}
            return JSONResponse(value, headers={"Cache-Control": "no-store"})
        except BoardBusy as error:
            return JSONResponse({"error": str(error)}, status_code=409)
        except KeyError as error:
            return JSONResponse({"error": str(error.args[0])}, status_code=404)
        except ValidationError as error:
            detail = error.errors(include_input=False, include_context=False)[0]
            return JSONResponse(
                {"error": f"{' / '.join(map(str, detail['loc']))}: {detail['msg']}"},
                status_code=400,
            )
        except (ValueError, json.JSONDecodeError) as error:
            return JSONResponse({"error": str(error)}, status_code=400)

    async def frame(request: Request):
        try:
            path = board.frame_path(
                request.path_params["item"], request.path_params["name"]
            )
        except ValueError as error:
            return JSONResponse({"error": str(error)}, status_code=404)
        return FileResponse(path, headers={"Cache-Control": "no-store"})

    async def export_observations(request: Request):
        try:
            path = board.export_observations()
        except BoardBusy as error:
            return JSONResponse({"error": str(error)}, status_code=409)
        except ValueError as error:
            return JSONResponse({"error": str(error)}, status_code=400)
        return FileResponse(
            path,
            filename="observations.zip",
            media_type="application/zip",
            headers={"Cache-Control": "no-store"},
        )

    return Starlette(
        routes=[
            Route("/", page),
            Route("/instruction-chat.js", chat_script),
            Route("/api/apps", apps),
            Route("/api/apps/{app_id}/skill", app_skill),
            Route("/api/checklist-examples", skill_tasks),
            Route("/api/skill-tasks", skill_tasks),
            Route("/api/state", state),
            Route("/api/chat", instruction_chat, methods=["GET", "POST"]),
            Route("/api/plan", update, methods=["PUT"]),
            Route("/api/control", control, methods=["POST"]),
            Route("/api/library", library, methods=["GET", "POST"]),
            Route(
                "/api/library/{identifier}",
                library,
                methods=["GET", "PUT", "PATCH", "DELETE"],
            ),
            Route("/api/library/{identifier}/load", library, methods=["POST"]),
            Route("/api/frame/{item}/{name}", frame),
            Route("/api/export/observations", export_observations),
        ],
        middleware=[
            Middleware(
                TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"]
            ),
            Middleware(LocalOrigin),
        ],
        lifespan=lifespan,
    )
