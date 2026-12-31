"""Loopback-only editor for an individual VST3 instance."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import sys
import threading

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
import soundfile
import uvicorn

from engine import web_server as web
from .automation import GLOBAL_CONTROLS, LAYER_CONTROLS
from .program import ROOT, SAMPLES, atomic_bytes, default_params, factory_path, pack
from . import user_presets


EDITOR_ROUTES = {
    "/api/samples", "/api/sample-pitch/{filepath:path}",
    "/api/wavetables", "/api/wavetables/import", "/api/wavetables/inspect",
    "/samples/{filepath:path}", "/api/freesound/search", "/api/freesound/cache",
    "/api/freesound/load_by_id", "/api/preset/load-yaml", "/api/export-preset",
    "/favicon.png", "/favicon.ico",
    "/browser-audio/codecs", "/browser-audio",
}


async def editor_job(request, operation):
    process = None
    try:
        body = await request.body()
        if len(body) > 2 * 1024 * 1024:
            return JSONResponse({"ok": False, "error": "Job settings are too large."}, status_code=413)
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-s", "-B", "-P", "-m", "vst3.editor_job", operation,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            env={**os.environ, "PYTHONPATH": str(ROOT)},
        )
        task = asyncio.create_task(process.communicate(body))
        while not task.done():
            await asyncio.wait({task}, timeout=0.15)
            if await request.is_disconnected():
                process.kill()
                await task
                return Response(status_code=499)
        stdout, _ = await task
        if process.returncode:
            raise ValueError("The MANTICE job stopped before it could finish.")
        result = json.loads(stdout)
        return JSONResponse(result["body"], status_code=result["status"])
    except (OSError, ValueError, KeyError) as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    finally:
        if process is not None and process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()


def start_editor(program):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(32)
    address = f"127.0.0.1:{listener.getsockname()[1]}"
    origin = f"http://{address}"
    token = secrets.token_urlsafe(32)
    application = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @application.middleware("http")
    async def authorize(request: Request, call_next):
        if request.headers.get("host") != address:
            return Response(status_code=403)
        if request.url.path == f"/vst3/open/{token}":
            reply = RedirectResponse("/", status_code=303)
            reply.set_cookie("mantice_editor", token, httponly=True, samesite="strict")
            reply.headers["Referrer-Policy"] = "no-referrer"
            return reply
        if not secrets.compare_digest(request.cookies.get("mantice_editor", ""), token):
            return Response(status_code=403)
        if request.method not in ("GET", "HEAD") and request.headers.get("origin") != origin:
            return Response(status_code=403)
        reply = await call_next(request)
        reply.headers["Content-Security-Policy"] = (
            "default-src 'self' blob: data:; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' blob:; "
            "style-src 'self' 'unsafe-inline'; connect-src 'self'; media-src 'self' blob: data: https://cdn.freesound.org; frame-ancestors 'none'; "
            "base-uri 'none'; object-src 'none'; form-action 'none'"
        )
        reply.headers["X-Content-Type-Options"] = "nosniff"
        reply.headers["Referrer-Policy"] = "no-referrer"
        return reply

    @application.get("/")
    async def index():
        html = (ROOT / "engine/static/index.html").read_text(encoding="utf-8")
        html = html.replace('<html lang="en">', '<html lang="en" class="mantice-vst3">', 1)
        return HTMLResponse(html.replace("</head>", '<script defer src="/vst3/editor.js"></script>\n</head>', 1))

    @application.get("/vst3/editor.js")
    async def editor_script():
        return FileResponse(ROOT / "vst3/editor.js", media_type="text/javascript")

    @application.get("/vst3/current")
    async def current():
        return program.serialized or {"params": default_params(), "seed": 42}

    @application.get("/vst3/automation")
    async def automation_controls():
        return {"global": GLOBAL_CONTROLS, "layer": LAYER_CONTROLS}

    @application.post("/vst3/pack")
    async def pack_program(request: Request):
        try:
            if int(request.headers.get("content-length", "0")) > 2 * 1024 * 1024:
                raise ValueError("Too many preset or journey settings.")
            return JSONResponse(pack(await request.json()))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @application.get("/api/presets")
    async def presets():
        entries = web._find_all_presets(include_community=False)
        for entry in entries:
            entry["path"] = Path(entry["path"]).relative_to(ROOT).as_posix()
        return entries

    @application.get("/vst3/my-presets")
    def my_presets():
        try:
            return {"ok": True, "presets": user_presets.list_presets()}
        except sqlite3.Error:
            return {"ok": False, "error": "Could not read My Presets."}

    @application.post("/vst3/my-presets")
    async def save_my_preset(request: Request):
        try:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > 2 * 1024 * 1024:
                    return {"ok": False, "error": "This preset is too large to save."}
                body.extend(chunk)
            entry = await asyncio.to_thread(user_presets.save_preset, json.loads(body))
            return {"ok": True, "preset": entry}
        except (ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
            return {"ok": False, "error": str(exc)}
        except (OSError, sqlite3.Error):
            return {"ok": False, "error": "Could not write to My Presets."}

    @application.get("/api/preset/load")
    def preset(path: str):
        try:
            if path.startswith(user_presets.PRESET_PATH):
                return {"ok": True, "saved": True, **user_presets.load_preset(path)}
            return {"ok": True, "params": web._preset_to_ui_params(web.load_preset(factory_path(path)))}
        except (ValueError, TypeError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        except sqlite3.Error:
            return {"ok": False, "error": "Could not read this saved preset."}

    @application.post("/vst3/import-sample")
    async def import_sample(request: Request):
        data = bytearray()
        try:
            async for chunk in request.stream():
                if len(data) + len(chunk) > 16 * 1024 * 1024:
                    raise ValueError("The audio file exceeds 16 MB.")
                data.extend(chunk)
            info = soundfile.info(io.BytesIO(data))
            extension = {"WAV": ".wav", "WAVEX": ".wav", "OGG": ".ogg", "FLAC": ".flac", "MP3": ".mp3"}.get(info.format)
            if not extension or not 1 <= info.frames <= info.samplerate * 120 or not 1 <= info.channels <= 2:
                raise ValueError("Choose a mono or stereo WAV, FLAC, OGG or MP3 up to two minutes long.")
            digest = hashlib.sha256(data).hexdigest()[:16]
            original = Path(request.headers.get("x-filename", "Sample")).stem
            stem = "".join(c if c.isascii() and c.isalnum() else "_" for c in original)[:48].strip("_") or "Sample"
            source = f"freesound_cache/{stem}_{digest}{extension}"
            atomic_bytes(SAMPLES / source, data)
            return {"ok": True, "source": source, "label": original}
        except (ValueError, RuntimeError, OSError) as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @application.post("/api/generate")
    async def generate(request: Request):
        return await editor_job(request, "generate")

    @application.post("/api/mutate")
    async def mutate(request: Request):
        return await editor_job(request, "mutate")

    for route in web.app.routes:
        if route.path in EDITOR_ROUTES:
            application.router.routes.append(route)
    server = uvicorn.Server(uvicorn.Config(application, log_level="critical", access_log=False,
                                            ws="none", proxy_headers=False))
    threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True).start()
    return f"{origin}/vst3/open/{token}"
