"""Run preset generation and mutation without competing with the DSP's RNG."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time

from engine import web_server as web
from .program import factory_path


class Body:
    def __init__(self, value):
        self.value = value

    async def json(self):
        return self.value


async def run(operation, body):
    if operation == "mutate" and body.get("path"):
        body["path"] = str(factory_path(body["path"]))
    endpoint = {"generate": web.generate_endpoint, "mutate": web.mutate_endpoint}[operation]
    response = await endpoint(Body(body))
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
        job, = sys.argv[1:]
        data = json.load(sys.stdin)
        result = asyncio.run(run(job, data))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        result = {"body": {"ok": False, "error": str(exc)}, "status": 400}
    output.write(json.dumps(result, allow_nan=False))
    output.flush()
