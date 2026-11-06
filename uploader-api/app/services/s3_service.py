from uuid import uuid4

import boto3
from botocore.config import Config

from app.core.config import get_settings


class S3Service:
    def __init__(self):
        settings = get_settings()

        self.bucket = settings.s3_bucket_name
        self.client = boto3.client(
            "s3",
            region_name=settings.aws_region,
            config=Config(signature_version="s3v4"),
        )

    def generate_upload_url(self) -> dict:
        job_id = str(uuid4())
        object_key = f"imports/{job_id}/students.csv"

        url = self.client.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": self.bucket,
                "Key": object_key,
                "ContentType": "text/csv",
            },
            ExpiresIn=300,
            HttpMethod="PUT",
        )

        return {
            "job_id": job_id,
            "upload_url": url,
            "object_key": object_key,
            "expires_in": 300,
        }
