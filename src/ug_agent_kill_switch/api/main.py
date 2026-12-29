"""Inbound adapter: the FastAPI app. Serves the JSON API under /api and the built React UI at /.

Run locally: ``uv run uvicorn ug_agent_kill_switch.api.main:app --reload`` (``KS_BACKEND=memory``
for the offline demo estate). On Databricks Apps, the bundle app config (resources/kill_switch_app.yml) runs the same module.
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ug_agent_kill_switch.api.routes import kill_switch
from ug_agent_kill_switch.domains.models import InvalidRequest, KillSwitchError, NotAuthorized, NotFound
from ug_agent_kill_switch.settings import PROJECT_ROOT

log = logging.getLogger("ug_agent_kill_switch")
app = FastAPI(title="UG Agent Kill Switch", version="0.1.0")
app.include_router(kill_switch.router)

STATUS = {NotFound: 404, NotAuthorized: 403, InvalidRequest: 400}


@app.exception_handler(KillSwitchError)
async def domain_error(_: Request, exc: KillSwitchError) -> JSONResponse:
    return JSONResponse({"error": type(exc).__name__, "message": str(exc)}, status_code=STATUS.get(type(exc), 400))


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    msg = "; ".join(f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors())
    return JSONResponse({"error": "InvalidRequest", "message": msg}, status_code=422)


@app.exception_handler(Exception)
async def unexpected(_: Request, exc: Exception) -> JSONResponse:
    error_id = uuid.uuid4().hex[:8]
    log.exception("Unhandled error %s", error_id)
    first = (str(exc).strip().splitlines() or [type(exc).__name__])[0][:300]
    return JSONResponse({"error": "InternalError", "message": f"{first} (error id {error_id}; details in the app logs)"},
                        status_code=500)


DIST = PROJECT_ROOT / "ui" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        file = DIST / path
        if path and file.is_file() and Path(file).resolve().is_relative_to(DIST.resolve()):
            return FileResponse(file)
        return FileResponse(DIST / "index.html")
