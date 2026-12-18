from b2sdk.v2 import InMemoryAccountInfo, B2Api
import os
import traceback
from flask import current_app


info = InMemoryAccountInfo()
b2_api = B2Api(info)
B2_APPLICATION_KEY_ID = os.getenv("B2_KEY_ID")
B2_APPLICATION_KEY = os.getenv("B2_APPLICATION_KEY")
B2_BUCKET_NAME = os.getenv("B2_BUCKET_NAME", "leafmods-mods")
B2_PUBLIC_URL = os.getenv(
    "B2_PUBLIC_URL", f"https://cdn.leafmods.com/file/{B2_BUCKET_NAME}"
)



def upload_to_b2(local_path, remote_path):
    current_app.logger.info("🔍 DEBUG: Starting B2 upload")
    if not (B2_APPLICATION_KEY_ID and B2_APPLICATION_KEY):
        current_app.logger.error("❌ B2 credentials missing!")
        return None
    if not os.path.exists(local_path):
        current_app.logger.error("❌ File does not exist")
        return None
    try:
        b2_api.authorize_account("production", B2_APPLICATION_KEY_ID, B2_APPLICATION_KEY)
        bucket = b2_api.get_bucket_by_name(B2_BUCKET_NAME)
        with open(local_path, "rb") as f:
            data = f.read()
        info = bucket.upload_bytes(data, remote_path)
        return f"{B2_PUBLIC_URL}/{remote_path}"
    except Exception as e:
        current_app.logger.error("❌ B2 upload failed: %s", e)
        current_app.logger.error(traceback.format_exc())
        return None
