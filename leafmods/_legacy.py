from leafmods.extensions import limiter
from leafmods.services import scanning, storage, images
from leafmods.services.analytics import track
from leafmods.utils import slugify
from flask import render_template, request, redirect, url_for, session, flash, jsonify, abort, send_from_directory
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
import os
import re
import tempfile
import bleach
import traceback
import secrets
from flask import current_app


def get_mod(mod_id):
    from db import get_db_connection
    """Helper function to get a single mod by ID"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT m.*, g.name AS game_name,
            u.username AS uploader_username
        FROM mods m
        JOIN users u ON m.uploader_id = u.id
        JOIN games g ON m.game_id = g.id
        WHERE m.id = %s
    """, (mod_id,))
    mod = cursor.fetchone()
    conn.close()
    return mod

SUPPORTED_DOMAINS = ["ko-fi.com", "patreon.com", "buymeacoffee.com", "gumroad.com", "paypal.me", "paypal.com"]

_slug_re = re.compile(r"[^a-z0-9]+")

def home():
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT g.id, g.name, SUM(m.downloads) AS total_downloads
        FROM games g
        LEFT JOIN mods m ON g.id = m.game_id
        GROUP BY g.id, g.name
        ORDER BY total_downloads DESC
    """)
    games = cursor.fetchall()
    
    # Get bookmark status for each game if user is authenticated
    bookmarked_games = set()
    if current_user.is_authenticated:
        cursor.execute("SELECT game_id FROM game_bookmarks WHERE user_id = %s", (current_user.id,))
        bookmarked_games = {row["game_id"] for row in cursor.fetchall()}
    
    conn.close()
    return render_template("index.html", games=games, bookmarked_games=bookmarked_games)

def game_images(filename):
    return send_from_directory(os.path.join(current_app.static_folder, "img/games"), filename)

@limiter.limit("10 per minute")
@login_required
def upload():
    from db import get_db_connection
    if request.method == "GET":
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM games")
        games = cursor.fetchall()
        conn.close()
        return render_template("upload.html", games=games)

    try:
        mod_name = bleach.clean(request.form.get("mod_name", "").strip(), tags=[], attributes={}, strip=True)
        game_id = request.form.get("game_id")
        description = bleach.clean(request.form.get("description", "").strip(), tags=[], attributes={}, strip=True)
        tags = bleach.clean(request.form.get("tags", "").strip(), tags=[], attributes={}, strip=True)
        dependencies = bleach.clean(request.form.get("dependencies", "").strip(), tags=[], attributes={}, strip=True)
        version = bleach.clean(request.form.get("version", "").strip(), tags=[], attributes={}, strip=True)
        mod_file = request.files.get("mod_file")
        thumbnail_file = request.files.get("thumbnail")
        gallery_files = request.files.getlist("gallery_images")
        game_version = bleach.clean(request.form.get("game_version", "").strip(), tags=[], attributes={}, strip=True)

        if not mod_file or not mod_file.filename.lower().endswith(".zip"):
            return jsonify({"ok": False, "error": "Only .zip files are allowed!"}), 400

        safe_mod_filename = secure_filename(mod_file.filename)
        if "/" in safe_mod_filename or "\\" in safe_mod_filename:
            return jsonify({"ok": False, "error": "Invalid filename!"}), 400

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT 1 FROM mods WHERE title = %s", (mod_name,))
        if cursor.fetchone():
            conn.close()
            return jsonify({"ok": False, "error": "Mod title already exists. Please choose a different name."}), 400

        cursor.execute(
            """
            SELECT COUNT(*) AS recent_uploads
            FROM mods
            WHERE uploader_id=%s AND created_at > DATE_SUB(NOW(), INTERVAL 1 HOUR)
            """,
            (current_user.id,),
        )
        if cursor.fetchone()["recent_uploads"] >= 5:
            conn.close()
            return jsonify({"ok": False, "error": "Upload limit exceeded. Please wait before uploading more mods."}), 400

        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".zip")
        mod_file.save(tmp_path)
        file_hash, error = scanning.validate_mod_zip(tmp_path, mod_file.filename)
        if error:
            os.close(tmp_fd); os.remove(tmp_path); conn.close()
            return jsonify({"ok": False, "error": error}), 400

        cursor.execute("SELECT title, uploader_id FROM mods WHERE file_hash=%s", (file_hash,))
        duplicate_file = cursor.fetchone()
        if duplicate_file:
            os.close(tmp_fd); os.remove(tmp_path); conn.close()
            if duplicate_file["uploader_id"] == current_user.id:
                return jsonify({"ok": False, "error": "You have already uploaded this exact file."}), 400
            return jsonify({"ok": False, "error": f"This file has already been uploaded as '{duplicate_file['title']}'."}), 400

        cursor.execute("SELECT name FROM games WHERE id=%s", (game_id,))
        game = cursor.fetchone()
        if not game:
            os.close(tmp_fd); os.remove(tmp_path); conn.close()
            return jsonify({"ok": False, "error": "Game not found!"}), 400

        game_slug = slugify(game["name"])
        storage_prefix = f"{game_slug}/{slugify(mod_name)}-{secrets.token_hex(6)}"

        remote_zip = f"{storage_prefix}.zip"
        file_url = storage.upload_to_b2(tmp_path, remote_zip)
        os.close(tmp_fd); os.remove(tmp_path)
        if not file_url:
            conn.close()
            return jsonify({"ok": False, "error": "Failed to upload to storage."}), 400

        thumbnail_url = None
        if thumbnail_file and thumbnail_file.filename:
            thumb_base = f"{storage_prefix}_thumb"
            t800, t400 = images.save_web_images(thumbnail_file, thumb_base)
            thumbnail_url = t800 or t400

        cursor.execute(
            """
            INSERT INTO mods (title, file_url, uploader_id, game_id, description, thumbnail_url,
                              scan_status, version, game_version, file_hash, tags, dependencies)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (mod_name, file_url, current_user.id, game_id, description, thumbnail_url,
             "safe", version, game_version, file_hash, tags, dependencies),
        )
        mod_id = cursor.lastrowid

        gallery_files = [g for g in gallery_files if g and g.filename]
        for i, gallery_img in enumerate(gallery_files, start=1):
            if not gallery_img.filename.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
                continue
            gallery_img.seek(0, 2); size = gallery_img.tell(); gallery_img.seek(0)
            if size > 10 * 1024 * 1024:
                continue
            gallery_base = f"{storage_prefix}_gallery_{i}"
            g800, g400 = images.save_web_images(gallery_img, gallery_base)
            url = g800 or g400
            if url:
                cursor.execute("INSERT INTO mod_images (mod_id, image_url) VALUES (%s,%s)", (mod_id, url))

        conn.commit()
        conn.close()

        return jsonify({"ok": True, "mod_id": mod_id, "redirect_url": url_for("mod_page", mod_id=mod_id)}), 201

    except Exception as e:
        current_app.logger.error("Upload error: %s", e)
        current_app.logger.error(traceback.format_exc())
        try:
            if "tmp_fd" in locals(): os.close(tmp_fd)
            if "tmp_path" in locals() and os.path.exists(tmp_path): os.remove(tmp_path)
        except Exception:
            pass
        try:
            if "conn" in locals(): conn.close()
        except Exception:
            pass
        return jsonify({"ok": False, "error": "An unexpected error occurred during upload."}), 500

def mods(game_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Pull game + counts (+ total downloads)
    cursor.execute("""
        SELECT
          g.*,
          (SELECT COUNT(*) FROM mods m WHERE m.game_id = g.id)                             AS mod_count,
          (SELECT COUNT(*) FROM game_bookmarks gb WHERE gb.game_id = g.id)                 AS bookmark_count,
          (SELECT COALESCE(SUM(m2.downloads), 0) FROM mods m2 WHERE m2.game_id = g.id)     AS total_downloads
        FROM games g
        WHERE g.id = %s
        LIMIT 1
    """, (game_id,))
    game = cursor.fetchone()
    if not game:
        conn.close()
        abort(404)

    cursor.execute("""
        SELECT *
        FROM mods
        WHERE game_id = %s
        ORDER BY downloads DESC
    """, (game_id,))
    mods_list = cursor.fetchall()

    game_bookmarked = False
    bookmarked_mods = set()
    if current_user.is_authenticated:
        cursor.execute("""
            SELECT 1 FROM game_bookmarks
            WHERE user_id = %s AND game_id = %s
            LIMIT 1
        """, (current_user.id, game_id))
        game_bookmarked = cursor.fetchone() is not None

        cursor.execute("""
            SELECT mb.mod_id
            FROM mod_bookmarks mb
            JOIN mods m ON mb.mod_id = m.id
            WHERE mb.user_id = %s AND m.game_id = %s
        """, (current_user.id, game_id))
        bookmarked_mods = {row["mod_id"] for row in cursor.fetchall()}

    conn.close()

    return render_template(
        "mods.html",
        game=game,
        mods=mods_list,
        game_bookmarked=game_bookmarked,
        bookmarked_mods=bookmarked_mods,
        user=session.get("user")
    )

def mod_page(mod_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT m.*, g.name AS game_name,
               u.username AS uploader_username,
               u.kofi_link AS uploader_kofi_link,
               u.patreon_link AS uploader_patreon_link,
               u.paypal_link AS uploader_paypal_link
        FROM mods m
        JOIN users u ON m.uploader_id = u.id
        JOIN games g ON m.game_id = g.id
        WHERE m.id = %s
    """, (mod_id,))
    mod = cursor.fetchone()
    
    if not mod:
        conn.close()
        abort(404)
    
    # comments
    cursor.execute("""
        SELECT mc.id, mc.comment, mc.created_at, mc.likes, u.username
        FROM mod_comments mc
        JOIN users u ON mc.user_id = u.id
        WHERE mc.mod_id = %s
        ORDER BY mc.likes DESC, mc.created_at DESC
    """, (mod_id,))
    comments = cursor.fetchall()
    
    # user interactions
    if current_user.is_authenticated:
        cursor.execute("SELECT 1 FROM mod_votes WHERE mod_id = %s AND user_id = %s", (mod_id, current_user.id))
        user_liked_mod = cursor.fetchone() is not None
        cursor.execute("SELECT comment_id FROM comment_votes WHERE user_id = %s", (current_user.id,))
        liked_comments = {row["comment_id"] for row in cursor.fetchall()}
        # Check if mod is bookmarked
        cursor.execute("SELECT 1 FROM mod_bookmarks WHERE user_id = %s AND mod_id = %s",
                      (current_user.id, mod_id))
        mod_bookmarked = cursor.fetchone() is not None
    else:
        user_liked_mod = False
        liked_comments = set()
        mod_bookmarked = False
    
    # gallery
    cursor.execute("SELECT image_url FROM mod_images WHERE mod_id = %s", (mod_id,))
    gallery_rows = cursor.fetchall()
    mod["gallery"] = [row["image_url"] for row in gallery_rows]
    
    conn.close()
    game = {"id": mod["game_id"], "name": mod["game_name"]}
    
    track("view", mod_id=mod_id, game_id=mod["game_id"])
    return render_template("mod_page.html",
                          mod=mod,
                          game=game,
                          comments=comments,
                          liked_comments=liked_comments,
                          user_liked_mod=user_liked_mod,
                          mod_bookmarked=mod_bookmarked,
                          user=session.get("user"))

def download_page(game_id, mod_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM mods WHERE id=%s AND game_id=%s", (mod_id, game_id))
    mod = cursor.fetchone()
    conn.close()
    if not mod:
        abort(404)
    return render_template("download.html", mod=mod, user=session.get("user"))

@limiter.limit("5 per minute")
def download_mod(mod_id):
    from db import get_db_connection
    # Bot protection
    ua = (request.headers.get("User-Agent") or "").lower()
    if any(bad in ua for bad in ("python-requests", "curl", "wget")):
        abort(403)
    
    # Get mod from database
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM mods WHERE id=%s", (mod_id,))
    mod = cursor.fetchone()
    
    if not mod:
        conn.close()
        return "Mod not found", 404
    
    # Update download count
    cursor.execute("UPDATE mods SET downloads = downloads + 1 WHERE id=%s", (mod_id,))
    conn.commit()
    conn.close()
    
    # Analytics tracking
    uid = current_user.id if current_user.is_authenticated else None
    track("download", user_id=uid, mod_id=mod["id"], game_id=mod["game_id"])
    
    # Redirect to file
    return redirect(mod["file_url"])

@login_required
def edit_mod(mod_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute(
        """
        SELECT m.*, g.name AS game_name
        FROM mods m
        JOIN games g ON m.game_id = g.id
        WHERE m.id = %s AND m.uploader_id = %s
        """,
        (mod_id, current_user.id),
    )
    mod = cursor.fetchone()
    if not mod:
        conn.close()
        abort(404)

    if request.method == "GET":
        conn.close()
        return render_template("edit_mod.html", mod=mod)

    # ----- POST -----
    title = bleach.clean(request.form.get("mod_name", "").strip(), tags=[], attributes={}, strip=True)
    description = bleach.clean(request.form.get("description", "").strip(), tags=[], attributes={}, strip=True)
    version = bleach.clean(request.form.get("version", "").strip(), tags=[], attributes={}, strip=True)
    tags_text = bleach.clean(request.form.get("tags", "").strip(), tags=[], attributes={}, strip=True)
    dependencies = bleach.clean(request.form.get("dependencies", "").strip(), tags=[], attributes={}, strip=True)
    mod_file = request.files.get("mod_file")
    thumbnail = request.files.get("thumbnail")
    game_version = bleach.clean(request.form.get("game_version", "").strip(), tags=[], attributes={}, strip=True)

    update_fields = {
        "title": title,
        "description": description,
        "version": version,
        "game_version": game_version,
        "tags": tags_text,
        "dependencies": dependencies,
    }

    game_slug = slugify(mod["game_name"])
    storage_prefix = f'{game_slug}/{slugify(title or mod["title"])}-{secrets.token_hex(6)}'

    # optional new zip
    if mod_file and mod_file.filename:
        with tempfile.NamedTemporaryFile(suffix=".zip") as tmp_z:
            mod_file.save(tmp_z.name)
            file_hash, error = scanning.validate_mod_zip(tmp_z.name, mod_file.filename)
            if not error:
                cursor.execute("SELECT 1 FROM mods WHERE file_hash=%s AND id<>%s", (file_hash, mod_id))
                if cursor.fetchone():
                    error = "This file has already been uploaded for another mod."
            if not error:
                new_url = storage.upload_to_b2(tmp_z.name, f"{storage_prefix}.zip")
                if not new_url:
                    error = "Failed to upload to storage."
            if error:
                flash(error, "danger")
                conn.close()
                return redirect(url_for("edit_mod", mod_id=mod_id))

        update_fields["file_url"] = new_url
        update_fields["file_hash"] = file_hash

    # optional new thumbnail
    if thumbnail and thumbnail.filename:
        base = f"{storage_prefix}_thumb"
        t800, t400 = images.save_web_images(thumbnail, base)
        if t800 or t400:
            update_fields["thumbnail_url"] = t800 or t400

    sql = "UPDATE mods SET " + ", ".join([f"{field} = %s" for field in update_fields.keys()]) + " WHERE id = %s"
    values = list(update_fields.values()) + [mod_id]

    try:
        cursor.execute(sql, values)
        conn.commit()
    except Exception as e:
        current_app.logger.error("SQL update failed: %s", e)
        conn.rollback()
        conn.close()
        abort(500)
    finally:
        conn.close()

    # analytics (best-effort)
    try:
        track("edit", user_id=current_user.id, mod_id=mod_id)
    except Exception:
        current_app.logger.debug("track(edit) failed", exc_info=True)

    return redirect(url_for("account.account"))

def privacy_policy():
    return render_template("privacy-policy.html")

def register_routes(app):
    app.add_url_rule('/', view_func=home)
    app.add_url_rule('/img/games/<path:filename>', view_func=game_images)
    app.add_url_rule('/upload', view_func=upload, methods=['GET', 'POST'])
    app.add_url_rule('/mods/<int:game_id>', view_func=mods)
    app.add_url_rule('/mod/<int:mod_id>', view_func=mod_page)
    app.add_url_rule('/mods/<int:game_id>/<int:mod_id>/download', view_func=download_page)
    app.add_url_rule('/download/<int:mod_id>', view_func=download_mod)
    app.add_url_rule('/edit/<int:mod_id>', view_func=edit_mod, methods=['GET', 'POST'])
    app.add_url_rule('/privacy-policy', view_func=privacy_policy)
