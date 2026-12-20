"""Run editor exports and generators without competing with the DSP's RNG."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys
import threading
import time

from starlette.responses import FileResponse
from engine import config, web_server as web
from .program import engine_params, factory_path


class Body:
    def __init__(self, value):
        self.value = value

    async def json(self):
        return self.value


async def run(operation, directory, body):
    web._EXPORTS_DIR = directory
    web.app.state.local_web_interface = True
    if operation in ("render", "journey"):
        if body.get("format") not in {"wav", "flac", "ogg", "mp3"}:
            raise ValueError("Unsupported audio format.")
        if operation == "render":
            engine_params(body["params"])
        else:
            for step in body["steps"]:
                if not step.get("params"):
                    path = factory_path(step["preset_path"])
                    step["params"] = web._preset_to_ui_params(web.load_preset(path))
                engine_params(step["params"])
        if operation == "journey" or body.get("hires"):
            config.set_hires()
    elif operation == "mutate" and body.get("path"):
        body["path"] = str(factory_path(body["path"]))

    endpoint = {
        "render": web.render_endpoint, "journey": web.render_journey_endpoint,
        "generate": web.generate_endpoint, "mutate": web.mutate_endpoint,
    }[operation]
    response = await endpoint(Body(body))
    if isinstance(response, FileResponse):
        path = Path(response.path).resolve()
        return {"file": path.name, "media": response.media_type}
    return {"body": json.loads(response.body), "status": response.status_code}


def monitor_parent(parent):
    while os.getppid() == parent:
        time.sleep(0.25)
    os._exit(1)


if __name__ == "__main__":
    output = sys.stdout
    sys.stdout = sys.stderr
    threading.Thread(target=monitor_parent, args=(os.getppid(),), daemon=True).start()
    try:
        job, temporary = sys.argv[1:]
        data = json.load(sys.stdin)
        result = asyncio.run(run(job, Path(temporary), data))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        result = {"body": {"ok": False, "error": str(exc)}, "status": 400}
    output.write(json.dumps(result, allow_nan=False))
    output.flush()
