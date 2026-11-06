# Upload and Process Large CSV

About 1MB of csv file contains the course student information need to upload using http requestd. Need to process that and store in the postgresql. 

- First upload csv to s3
- using the lambda function process and store them in the db
- retrieve from db

## Diagram

![Architecture diagram](./diagram.svg)

## Run the API

### Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)

### Setup

From the repository root:

```bash
cd uploader-api
cp .env.example .env
uv sync
```

Update `.env` with your AWS, S3, and PostgreSQL settings.

### Start the development server

```bash
uv run fastapi dev app/main.py
```

The API will be available at http://127.0.0.1:8000. OpenAPI documentation is available at http://127.0.0.1:8000/docs.

To verify that the server is running:

```bash
curl http://127.0.0.1:8000/health
```
