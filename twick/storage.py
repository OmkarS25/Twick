"""Storage backends for Twick.

RustFS speaks the S3 API, so Django can treat it like any object store. The
only RustFS-specific piece is lazy bucket provisioning: Docker starts the web
container and the storage container independently, and a fresh volume has no
bucket yet. Creating it on the first upload keeps deployment one-command and
avoids a separate init container.
"""

import json
import logging

from django.conf import settings
from storages.backends.s3 import S3Storage

logger = logging.getLogger(__name__)


class RustFSMediaStorage(S3Storage):
    """S3 storage that makes sure the media bucket exists before the first write."""

    _bucket_ready = False

    def _ensure_bucket(self):
        if self._bucket_ready:
            return

        client = self.connection.meta.client
        bucket = self.bucket_name

        try:
            client.head_bucket(Bucket=bucket)
        except Exception:
            create_kwargs = {"Bucket": bucket}
            region = self.region_name
            if region and region != "us-east-1":
                create_kwargs["CreateBucketConfiguration"] = {
                    "LocationConstraint": region
                }
            client.create_bucket(**create_kwargs)
            logger.info("Created RustFS bucket %s", bucket)

        # Public-read objects let normal <img>/<video> tags load media without
        # signed URL churn. A signed-URL deployment can opt out with
        # S3_QUERYSTRING_AUTH=1.
        if not getattr(settings, "AWS_QUERYSTRING_AUTH", False):
            policy = {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Sid": "PublicReadGetObject",
                        "Effect": "Allow",
                        "Principal": "*",
                        "Action": ["s3:GetObject"],
                        "Resource": [f"arn:aws:s3:::{bucket}/*"],
                    }
                ],
            }
            try:
                client.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))
            except Exception as exc:
                # Some S3-compatible servers reject bucket policies. Uploads
                # still work; the operator can make the bucket public in the
                # RustFS console at :9001.
                logger.warning("Could not set public-read policy on %s: %s", bucket, exc)

        self._bucket_ready = True

    def _save(self, name, content):
        self._ensure_bucket()
        return super()._save(name, content)
