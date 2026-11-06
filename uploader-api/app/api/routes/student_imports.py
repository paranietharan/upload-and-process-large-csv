
from fastapi import APIRouter

from app.services.s3_service import S3Service

router = APIRouter(
    prefix="/student-imports",
    tags=["Student Imports"],
)


@router.post("/upload-url")
def generate_upload_url():
    service = S3Service()
    return service.generate_upload_url()
