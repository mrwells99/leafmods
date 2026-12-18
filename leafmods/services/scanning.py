import hashlib
import logging
import os
import subprocess
import zipfile
import zlib


env = os.getenv("APP_ENV", "production").lower()


def clam_scan(path, timeout=120):
    for command in (
        ["clamdscan", "--no-summary", "--fdpass"],
        ["clamscan", "--no-summary", "--max-filesize=200M", "--max-scansize=200M"],
    ):
        try:
            result = subprocess.run(
                [*command, path], capture_output=True, text=True, timeout=timeout
            )
        except FileNotFoundError:
            continue
        except Exception:
            logging.getLogger("app").exception("ClamAV scan failed")
            return False, "File could not be scanned. Try again later."

        if result.returncode == 0:
            return True, None
        if result.returncode == 1:
            return False, "Potential security threat detected"
        return False, "File could not be scanned. Try again later."

    if env in ("dev", "development", "local") and os.getenv("ALLOW_UNSCANNED_UPLOADS") == "1":
        logging.getLogger("app").warning("Skipping malware scan because neither ClamAV binary is installed")
        return True, "scan skipped"
    return False, "File could not be scanned. Try again later."

def validate_mod_zip(path, filename):
    if not filename.lower().endswith(".zip"):
        return None, "Only .zip files are allowed!"
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.testzip() is not None:
                return None, "Corrupted ZIP file."
            disallowed_exts = (".exe", ".dll", ".bat", ".js", ".vbs", ".scr", ".com")
            for name in archive.namelist():
                if name.lower().endswith(disallowed_exts):
                    return None, f"ZIP contains disallowed file: {name}"
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error):
        return None, "Invalid ZIP file."

    ok, reason = clam_scan(path, timeout=120)
    if not ok:
        return None, reason

    with open(path, "rb") as archive:
        return hashlib.file_digest(archive, "sha256").hexdigest(), None
