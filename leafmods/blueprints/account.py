from leafmods.utils import is_valid_support_link
from flask import Blueprint
from flask import render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user


bp = Blueprint("account", __name__)


@bp.route('/account')
@login_required
def account():
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM mods WHERE uploader_id=%s", (current_user.id,))
    user_mods = cursor.fetchall()
    mod_count = len(user_mods)
    if mod_count == 0:
        flash("You must upload a mod before setting a support link.", "error")
    upload_count = mod_count
    download_total = sum((mod["downloads"] or 0) for mod in user_mods)
    conn.close()
    return render_template(
        "account.html",
        user=current_user, user_mods=user_mods,
        upload_count=upload_count, download_total=download_total,
        user_has_mods=(mod_count > 0)
    )

@bp.route('/user/<username>')
def user_profile(username):
    from db import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM users WHERE username=%s", (username,))
    user = cursor.fetchone()
    if not user:
        conn.close(); abort(404)
    cursor.execute(
        """
        SELECT mods.*, games.name AS game_name
        FROM mods
        JOIN games ON mods.game_id = games.id
        WHERE uploader_id=%s
        """,
        (user["id"],),
    )
    mods = cursor.fetchall()
    conn.close()
    return render_template("user_profile.html", user=user, mods=mods)

@bp.route('/set_kofi_link', methods=['POST'])
@login_required
def set_kofi_link():
    from db import get_db_connection
    link = (request.form.get('kofi_link') or '').strip()
    
    print(f"DEBUG - Received Ko-fi link: '{link}'")  # Debug
    print(f"DEBUG - User ID: {current_user.id}")     # Debug
    
    if link and not is_valid_support_link(link):
        print("DEBUG - Invalid link")  # Debug
        flash("Unsupported link. Use Ko-fi / Patreon / BMC / Gumroad / PayPal.", "danger")
        return redirect(url_for('account.account'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    print(f"DEBUG - About to execute UPDATE with link='{link}' and user_id={current_user.id}")  # Debug
    cur.execute("UPDATE users SET kofi_link=%s WHERE id=%s", (link, current_user.id))
    rows_affected = cur.rowcount
    print(f"DEBUG - Rows affected: {rows_affected}")  # Debug
    conn.commit()
    conn.close()
    
    flash("Ko-fi link updated!", "success")
    return redirect(url_for('account.account'))

@bp.route('/set_patreon_link', methods=['POST'])
@login_required
def set_patreon_link():
    from db import get_db_connection
    link = (request.form.get('patreon_link') or '').strip()
    if link and not is_valid_support_link(link):
        flash("Unsupported link. Use Ko-fi / Patreon / BMC / Gumroad / PayPal.", "danger")
        return redirect(url_for('account.account'))
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("UPDATE users SET patreon_link=%s WHERE id=%s", (link, current_user.id))
    conn.commit(); conn.close()
    flash("Patreon link updated!", "success")
    return redirect(url_for('account.account'))

@bp.route('/set_paypal_link', methods=['POST'])
@login_required
def set_paypal_link():
    from db import get_db_connection
    link = (request.form.get('paypal_link') or '').strip()
    if link and not is_valid_support_link(link):
        flash("Unsupported link. Use Ko-fi / Patreon / BMC / Gumroad / PayPal.", "danger")
        return redirect(url_for('account.account'))
    conn = get_db_connection(); cur = conn.cursor()
    cur.execute("UPDATE users SET paypal_link=%s WHERE id=%s", (link, current_user.id))
    conn.commit(); conn.close()
    flash("PayPal link updated!", "success")
    return redirect(url_for('account.account'))

@bp.route('/bookmarks')
@login_required
def bookmarks():
    from db import get_db_connection
    """Display user's bookmarked games and mods"""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Get bookmarked games
    cursor.execute("""
        SELECT g.id, g.name, gb.created_at as bookmarked_at,
               SUM(m.downloads) AS total_downloads
        FROM game_bookmarks gb
        JOIN games g ON gb.game_id = g.id
        LEFT JOIN mods m ON g.id = m.game_id
        WHERE gb.user_id = %s
        GROUP BY g.id, g.name, gb.created_at
        ORDER BY gb.created_at DESC
    """, (current_user.id,))
    bookmarked_games = cursor.fetchall()
    
    # Get bookmarked mods
    cursor.execute("""
        SELECT m.id, m.title, m.thumbnail_url, m.description, m.downloads,
               g.name as game_name, mb.created_at as bookmarked_at
        FROM mod_bookmarks mb
        JOIN mods m ON mb.mod_id = m.id
        JOIN games g ON m.game_id = g.id
        WHERE mb.user_id = %s
        ORDER BY mb.created_at DESC
    """, (current_user.id,))
    bookmarked_mods = cursor.fetchall()
    
    conn.close()
    return render_template("bookmarks.html", 
                         bookmarked_games=bookmarked_games, 
                         bookmarked_mods=bookmarked_mods)
