from uuid import uuid4

import boto3
from botocore.config import Config

from app.core.config import get_settings
from app.core.database import connect


class S3Service:
    def __init__(self):
        settings = get_settings()

        self.bucket = settings.s3_bucket_name
        self.client = boto3.client(
            "s3",
            region_name=settings.aws_region,
            # Sign the regional bucket hostname directly; redirects can change
            # the signed Host header and invalidate a presigned upload.
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "virtual", "us_east_1_regional_endpoint": "regional"},
            ),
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
                "IfNoneMatch": "*",
            },
            ExpiresIn=300,
            HttpMethod="PUT",
        )

        with connect() as conn:
            conn.execute('INSERT INTO import_jobs (id,s3_key) VALUES (%s,%s)', (job_id, object_key))
        return {
            "job_id": job_id,
            "upload_url": url,
            "object_key": object_key,
            "expires_in": 300,
            "headers": {"Content-Type": "text/csv", "If-None-Match": "*"},
        }
