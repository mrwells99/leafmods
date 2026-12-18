from leafmods.services import moderation
from leafmods.utils import _wants_json
from flask import Blueprint
from flask import request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
import bleach
from flask import current_app


bp = Blueprint("social", __name__)


@bp.route('/mod/<int:mod_id>/comment', methods=['POST'])
@login_required
def post_comment(mod_id):
    from db import get_db_connection
    raw = request.form.get("comment", "").strip()
    
    if not raw:
        if _wants_json():
            return jsonify({"ok": False, "error": "Comment cannot be empty."}), 400
        flash("Comment cannot be empty.", "warning")
        return redirect(url_for("mods.mod_page", mod_id=mod_id) + "#comments")
    
    content = bleach.clean(raw, tags=[], attributes={}, strip=True)
    content = content.replace('\n', '<br>')
    content = content.replace('\r\n', '<br>')
    
    ok_clean, reason = moderation.is_comment_clean(content)
    if not ok_clean:
        if _wants_json():
            return jsonify({"ok": False, "error": reason}), 400
        flash(reason, "warning")
        return redirect(url_for("mods.mod_page", mod_id=mod_id) + "#comments")

    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO mod_comments (mod_id, user_id, comment, created_at, likes)
            VALUES (%s, %s, %s, NOW(), 0)
            """,
            (mod_id, current_user.id, content),
        )
        conn.commit()
        current_app.logger.info(f"Comment inserted for mod {mod_id}")
        
    except Exception as e:
        current_app.logger.exception("Failed to insert comment")
        msg = "Couldn't post comment. Try again."
        if _wants_json():
            return jsonify({"ok": False, "error": msg}), 500
        flash(msg, "danger")
        return redirect(url_for("mods.mod_page", mod_id=mod_id) + "#comments")
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass

    if _wants_json():
        return jsonify({"ok": True, "message": "Comment posted."}), 201
    flash("Comment posted!", "success")
    return redirect(url_for("mods.mod_page", mod_id=mod_id) + "#comments")

@bp.route('/mod/<int:mod_id>/like', methods=['POST'])
@login_required
def toggle_mod_like(mod_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id FROM mod_votes WHERE mod_id=%s AND user_id=%s", (mod_id, current_user.id))
    vote = cursor.fetchone()
    if vote:
        cursor.execute("DELETE FROM mod_votes WHERE id=%s", (vote["id"],))
        cursor.execute("UPDATE mods SET upvotes = upvotes - 1 WHERE id=%s AND upvotes > 0", (mod_id,))
    else:
        cursor.execute("INSERT INTO mod_votes (mod_id, user_id) VALUES (%s,%s)", (mod_id, current_user.id))
        cursor.execute("UPDATE mods SET upvotes = upvotes + 1 WHERE id=%s", (mod_id,))
    conn.commit()
    conn.close()
    return redirect(request.referrer or url_for("mods.mod_page", mod_id=mod_id))

@bp.route('/comment/<int:comment_id>/like', methods=['POST'])
@login_required
def toggle_comment_like(comment_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id FROM comment_votes WHERE comment_id=%s AND user_id=%s", (comment_id, current_user.id))
    vote = cursor.fetchone()
    if vote:
        cursor.execute("DELETE FROM comment_votes WHERE id=%s", (vote["id"],))
        cursor.execute("UPDATE mod_comments SET likes = likes - 1 WHERE id=%s AND likes > 0", (comment_id,))
    else:
        cursor.execute("INSERT INTO comment_votes (comment_id, user_id) VALUES (%s,%s)", (comment_id, current_user.id))
        cursor.execute("UPDATE mod_comments SET likes = likes + 1 WHERE id=%s", (comment_id,))
    conn.commit()
    conn.close()
    return redirect(request.referrer or url_for("mods.home"))

@bp.route('/bookmark_game/<int:game_id>', methods=['POST'])
@login_required
def toggle_game_bookmark(game_id):
    from db import get_db_connection
    """Toggle bookmark status for a game"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Check if already bookmarked
    cursor.execute("SELECT id FROM game_bookmarks WHERE user_id = %s AND game_id = %s", 
                   (current_user.id, game_id))
    bookmark = cursor.fetchone()
    
    if bookmark:
        # Remove bookmark
        cursor.execute("DELETE FROM game_bookmarks WHERE id = %s", (bookmark["id"],))
        bookmarked = False
        flash("Game removed from bookmarks", "info")
    else:
        # Add bookmark
        cursor.execute("INSERT INTO game_bookmarks (user_id, game_id) VALUES (%s, %s)", 
                       (current_user.id, game_id))
        bookmarked = True
        flash("Game bookmarked!", "success")
    
    conn.commit()
    conn.close()
    
    # Return JSON for AJAX calls, otherwise redirect
    if request.headers.get('Content-Type') == 'application/json' or request.is_json:
        return jsonify({"bookmarked": bookmarked})
    
    return redirect(request.referrer or url_for('mods.mods', game_id=game_id))

@bp.route('/bookmark_mod/<int:mod_id>', methods=['POST'])
@login_required
def toggle_mod_bookmark(mod_id):
    from db import get_db_connection
    """Toggle bookmark status for a mod"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT id FROM mod_bookmarks WHERE user_id = %s AND mod_id = %s", 
                   (current_user.id, mod_id))
    bookmark = cursor.fetchone()
    
    if bookmark:
        cursor.execute("DELETE FROM mod_bookmarks WHERE id = %s", (bookmark["id"],))
        bookmarked = False
        flash("Mod removed from bookmarks", "info")
    else:
        cursor.execute("INSERT INTO mod_bookmarks (user_id, mod_id) VALUES (%s, %s)", 
                       (current_user.id, mod_id))
        bookmarked = True
        flash("Mod bookmarked!", "success")
    
    conn.commit()
    conn.close()
    
    if request.headers.get('Content-Type') == 'application/json' or request.is_json:
        return jsonify({"bookmarked": bookmarked})
    
    return redirect(request.referrer or url_for('mods.mod_page', mod_id=mod_id))
