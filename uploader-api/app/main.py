
from fastapi import FastAPI

from app.api.routes.student_imports import router as import_router
from app.core.config import get_settings

settings = get_settings()

app = FastAPI(title=settings.app_name)

app.include_router(import_router, prefix="/api/v1")


@app.get("/health")
def health_check():
    return {"status": "healthy"}
