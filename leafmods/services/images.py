import os
import tempfile
import traceback

from PIL import Image, ImageOps
from flask import current_app

from leafmods.services import storage


def save_web_images(file_storage, out_remote_prefix):
    current_app.logger.info(f"🔍 DEBUG: Starting image processing for prefix: {out_remote_prefix}")
    tmp_path = None; tmp800=None; tmp400=None
    try:
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            file_storage.save(tmp.name)
            tmp_path = tmp.name
        if not os.path.exists(tmp_path):
            return None, None
        with Image.open(tmp_path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im800 = im.copy(); im800.thumbnail((800, 800))
            tmp800 = tempfile.NamedTemporaryFile(suffix=".webp", delete=False)
            im800.save(tmp800.name, "WEBP", quality=85, method=6)
            im400 = im.copy(); im400.thumbnail((400, 400))
            tmp400 = tempfile.NamedTemporaryFile(suffix=".webp", delete=False)
            im400.save(tmp400.name, "WEBP", quality=85, method=6)
        url800 = storage.upload_to_b2(tmp800.name, out_remote_prefix + "-800.webp")
        url400 = storage.upload_to_b2(tmp400.name, out_remote_prefix + "-400.webp")
        return url800, url400
    except Exception as e:
        current_app.logger.error("❌ save_web_images error: %s", e)
        current_app.logger.error(traceback.format_exc())
        return None, None
    finally:
        for p in [tmp_path, tmp800.name if tmp800 else None, tmp400.name if tmp400 else None]:
            try:
                if p and os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass
