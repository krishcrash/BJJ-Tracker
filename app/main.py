"""BJJ Tracker: FastAPI app entry point."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .db import init_db
from .repo import ValidationError
from .routes import coach, dashboard, export, focus, home, importer, moves, sessions, sticking, tree
from .web import render


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="BJJ Tracker", lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")

for module in (home, sessions, moves, sticking, focus, coach, tree, dashboard, export, importer):
    app.include_router(module.router)


@app.exception_handler(ValidationError)
async def validation_error(request: Request, exc: ValidationError):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": str(exc)}, status_code=400)
    return render(request, "error.html", status_code=400, error=str(exc),
                  back=request.headers.get("referer") or "/")


@app.get("/health")
def health():
    return {"ok": True}
