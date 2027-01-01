import uuid

import boto3
from django.conf import settings


def _get_client():
    return boto3.client('s3',
                        endpoint_url=settings.S3_ENDPOINT_URL,
                        aws_access_key_id=settings.S3_ACCESS_KEY,
                        aws_secret_access_key=settings.S3_SECRET_KEY,
                        )


def upload_file(file, folder):
    """
    Stores an uploaded file (a Django UploadedFile) in the bucket under `folder` (e.g. 'ships/<ship_id>'), with a
    random name, and returns its public URL.
    """
    return store(file.read(), folder=folder, extension=file.name.rsplit('.', 1)[-1], content_type=file.content_type)


def store(content: bytes, *, folder, extension, content_type) -> str:
    """Stores `content` in the bucket under `folder`, with a random name, and returns its public URL."""
    key = f'{folder}/{uuid.uuid4().hex}.{extension}'  # object key in s3 (e.g. 'ships/{ship_id}/3f8a...c1.jpg')
    _get_client().put_object(Bucket=settings.S3_BUCKET_NAME, Key=key, Body=content, ContentType=content_type)
    return f'{settings.S3_PUBLIC_URL}/{key}'


def read_file(url) -> bytes:
    """The content of the stored file with this public URL."""
    return _get_client().get_object(Bucket=settings.S3_BUCKET_NAME, Key=_key(url))['Body'].read()


def delete_file(url):
    """Deletes the stored file with this public URL."""
    _get_client().delete_object(Bucket=settings.S3_BUCKET_NAME, Key=_key(url))


def _key(url) -> str:
    return url.rsplit(f'{settings.S3_PUBLIC_URL}/', 1)[-1]
