
from fastapi import FastAPI
import asyncio
from contextlib import asynccontextmanager
from threading import Event
from fastapi.middleware.cors import CORSMiddleware
from app.services.import_worker import run

from app.api.routes.student_imports import router as import_router
from app.core.config import get_settings

settings = get_settings()

@asynccontextmanager
async def lifespan(app):
    stop = Event()
    worker = asyncio.create_task(asyncio.to_thread(run, stop))
    try:
        yield
    finally:
        stop.set()
        await worker


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_methods=['GET', 'POST'], allow_headers=['Content-Type'])

app.include_router(import_router, prefix="/api/v1")


@app.get("/health")
def health_check():
    return {"status": "healthy"}
