"""Your own FastAPI app, plus one line for the SIP line.

Settings come from SIPLINE_* environment variables (see docs/sipline.md).
"""

import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import FastAPI

from shipvoice.sipline import router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("app")


@contextlib.asynccontextmanager
async def lifespan(
    app: FastAPI,
) -> AsyncIterator[None]:  # yours; the line runs inside it
    log.info("app lifespan start")
    yield
    log.info("app lifespan stop")


app = FastAPI(lifespan=lifespan)
app.include_router(router(), prefix="/lines")  # GET /lines shows the line's state


@app.get("/")
def health() -> dict[str, bool]:
    return {"ok": True}
