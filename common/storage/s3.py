"""
The ONLY file in the project that talks to AWS S3.

It is a Django "storage backend". Models use normal file fields:

    photo = models.FileField(upload_to="profile/", null=True, blank=True)

and Django sends the bytes to whichever storage is set in settings.STORAGES:
- AWS_S3_BUCKET set   -> this S3Storage class (production)
- AWS_S3_BUCKET empty -> files are saved in the local "media" folder (laptop)

To move to another provider later, change only this file (or STORAGES in
settings.py). Models, serializers and views stay the same.

What is saved in MySQL: only the path, e.g. "profile/user12.jpg".
What the API returns:
    "photo":     "profile/user12.jpg"        -> path (frontend may add its own prefix)
    "photo_url": "https://...signed..."      -> temporary link made on every request,
                                                never saved in the database

Rules:
- Keep the bucket private (Block Public Access ON). Links are temporary.
- Views decide WHO may see a file. This file only stores bytes and makes links.
"""
import logging
import mimetypes

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible
from rest_framework import status
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)


class S3Error(APIException):
    """
    Raised when a call to S3 fails. The API answers 503 with a friendly
    message; the real error goes to the log.
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "File storage is not available right now. Please try again later."

    def __init__(self, log_message=""):
        logger.error("S3 error: %s", log_message)
        super().__init__()


@deconstructible
class S3Storage(Storage):
    """Private S3 bucket. Uploading to an existing path replaces the file."""

    def __init__(self):
        self._client = None

    # -- setup -------------------------------------------------------------

    @property
    def bucket(self):
        if not settings.AWS_S3_BUCKET:
            raise S3Error("AWS_S3_BUCKET is not set in the environment.")
        return settings.AWS_S3_BUCKET

    @property
    def client(self):
        """Create the boto3 client only when it is first needed."""
        if self._client is None:
            import boto3
            from botocore.config import Config

            options = {
                "region_name": settings.AWS_S3_REGION,
                "config": Config(signature_version="s3v4", retries={"max_attempts": 3}),
            }
            # Empty keys -> boto3 uses the server's IAM role (recommended on AWS).
            if settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY:
                options["aws_access_key_id"] = settings.AWS_ACCESS_KEY_ID
                options["aws_secret_access_key"] = settings.AWS_SECRET_ACCESS_KEY
            if settings.AWS_S3_ENDPOINT_URL:
                options["endpoint_url"] = settings.AWS_S3_ENDPOINT_URL
            self._client = boto3.client("s3", **options)
        return self._client

    def _call(self, action, **kwargs):
        from boto3.exceptions import S3UploadFailedError
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            return getattr(self.client, action)(**kwargs)
        except (BotoCoreError, ClientError, S3UploadFailedError) as exc:
            raise S3Error(f"S3 {action} failed: {exc}") from exc

    # -- methods Django calls for FileField --------------------------------

    def _save(self, name, content):
        content.seek(0)
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        self._call(
            "upload_fileobj",
            Fileobj=content,
            Bucket=self.bucket,
            Key=name,
            ExtraArgs={"ContentType": content_type},
        )
        return name

    def _open(self, name, mode="rb"):
        response = self._call("get_object", Bucket=self.bucket, Key=name)
        return ContentFile(response["Body"].read(), name=name)

    def get_available_name(self, name, max_length=None):
        # The app builds unique paths itself, so the same path means "replace".
        return name

    def delete(self, name):
        if name:
            self._call("delete_object", Bucket=self.bucket, Key=name)

    def exists(self, name):
        return self.head(name) is not None

    def size(self, name):
        info = self.head(name)
        return info["size"] if info else 0

    def url(self, name):
        """Temporary link (AWS_S3_URL_EXPIRY_SECONDS). Never store it."""
        return self._call(
            "generate_presigned_url",
            ClientMethod="get_object",
            Params={"Bucket": self.bucket, "Key": name},
            ExpiresIn=settings.AWS_S3_URL_EXPIRY_SECONDS,
        )

    # -- extra helpers for big uploads (listing videos, batch 2) -----------

    def head(self, name):
        """Return {"size": bytes, "content_type": "..."} or None if missing."""
        from botocore.exceptions import ClientError

        try:
            result = self.client.head_object(Bucket=self.bucket, Key=name)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code in ("404", "NoSuchKey", "NotFound"):
                return None
            raise S3Error(f"S3 head failed: {exc}") from exc
        return {
            "size": result.get("ContentLength", 0),
            "content_type": result.get("ContentType", ""),
        }

    def create_upload_url(self, name, *, content_type, max_bytes):
        """
        Presigned POST so the app uploads a big file straight to S3. Afterwards
        the app calls a "finalize" API, which must call head() to check it.
        """
        return self._call(
            "generate_presigned_post",
            Bucket=self.bucket,
            Key=name,
            Fields={"Content-Type": content_type},
            Conditions=[
                {"Content-Type": content_type},
                ["content-length-range", 1, max_bytes],
            ],
            ExpiresIn=settings.AWS_S3_URL_EXPIRY_SECONDS,
        )


def file_url(file_field, request=None):
    """
    Temporary URL for a FileField value, or None when there is no file.
    Use it in serializers:  photo_url = file_url(user.photo, request)

    With S3 the link is already absolute. With local storage (laptop) it is
    "/media/...", so we add the server address when we have the request.
    """
    if not file_field:
        return None
    try:
        url = file_field.url
    except S3Error:
        return None
    if request is not None and url.startswith("/"):
        return request.build_absolute_uri(url)
    return url
