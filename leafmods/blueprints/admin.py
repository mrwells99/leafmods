from leafmods.utils import admin_required
from flask import Blueprint
from flask import render_template, request, redirect, url_for, flash
from flask_login import login_required


bp = Blueprint("admin", __name__)


@bp.route('/admin', methods=['GET'])
@login_required
@admin_required
def admin_panel():
    from db import get_db_connection
    search_query = request.args.get("q", "").strip().lower()
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    mods = []; users = []; comments = []
    if search_query:
        cursor.execute("SELECT * FROM mods WHERE LOWER(title) LIKE %s", (f"%{search_query}%",))
        mods = cursor.fetchall()
        cursor.execute(
            "SELECT * FROM users WHERE LOWER(username) LIKE %s OR LOWER(email) LIKE %s",
            (f"%{search_query}%", f"%{search_query}%"),
        )
        users = cursor.fetchall()
        cursor.execute(
            """
            SELECT mc.*, u.username, m.title AS mod_title, m.id AS mod_id
            FROM mod_comments mc
            JOIN users u ON mc.user_id = u.id
            JOIN mods m ON mc.mod_id = m.id
            WHERE LOWER(mc.comment) LIKE %s OR LOWER(u.username) LIKE %s OR LOWER(m.title) LIKE %s
            ORDER BY mc.created_at DESC
            """,
            (f"%{search_query}%", f"%{search_query}%", f"%{search_query}%"),
        )
        comments = cursor.fetchall()
    else:
        cursor.execute(
            """
            SELECT m.*, u.username AS uploader_name
            FROM mods m
            JOIN users u ON m.uploader_id = u.id
            ORDER BY m.created_at DESC
            """
        )
        mods = cursor.fetchall()
        cursor.execute("SELECT * FROM users WHERE is_banned = 0 ORDER BY id DESC")
        users = cursor.fetchall()
        cursor.execute(
            """
            SELECT mc.*, u.username, m.title AS mod_title, m.id AS mod_id
            FROM mod_comments mc
            JOIN users u ON mc.user_id = u.id
            JOIN mods m ON mc.mod_id = m.id
            ORDER BY mc.created_at DESC
            """
        )
        comments = cursor.fetchall()

    conn.close()
    return render_template("admin.html", mods=mods, users=users, comments=comments, query=search_query)

@bp.route('/admin/delete_mod/<int:mod_id>', methods=['POST'])
@login_required
@admin_required
def delete_mod(mod_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM mods WHERE id=%s", (mod_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("admin.admin_panel"))

@bp.route('/admin/delete_comment/<int:comment_id>', methods=['POST'])
@login_required
@admin_required
def delete_comment(comment_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM mod_comments WHERE id=%s", (comment_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("admin.admin_panel"))

@bp.route('/ban/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def ban_user(user_id):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET is_banned=1 WHERE id=%s", (user_id,))
    conn.commit()
    conn.close()
    flash("User has been banned.", "success")
    return redirect(url_for("admin.admin_panel"))
