from leafmods.services.analytics import track
from flask import Blueprint
from flask import request, jsonify
from flask_login import current_user
from flask import current_app


bp = Blueprint("search", __name__)


@bp.route('/search')
def search():
    from db import get_db_connection
    query = request.args.get('q')
    game_id = request.args.get('game_id')  # Optional game filter
    
    if not query:
        return jsonify({'games': [], 'mods': []})
    
    try:
        query = query.lower()
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        
        # Search games (only if no game_id filter)
        games = []
        if not game_id:
            cursor.execute("SELECT * FROM games WHERE LOWER(name) LIKE %s", ('%' + query + '%',))
            games = cursor.fetchall()
        
        # Search mods
        if game_id:
            cursor.execute("""
                SELECT m.*, u.username as uploader_username 
                FROM mods m 
                JOIN users u ON m.uploader_id = u.id 
                WHERE m.game_id = %s AND LOWER(m.title) LIKE %s 
                ORDER BY m.downloads DESC
            """, (game_id, '%' + query + '%'))
        else:
            cursor.execute("""
                SELECT m.*, u.username as uploader_username 
                FROM mods m 
                JOIN users u ON m.uploader_id = u.id 
                WHERE LOWER(m.title) LIKE %s 
                ORDER BY m.downloads DESC
            """, ('%' + query + '%',))
        mods = cursor.fetchall()
        
        # Add bookmark status
        bookmarked_games = set()
        bookmarked_mods = set()
        if current_user.is_authenticated:
            cursor.execute("SELECT game_id FROM game_bookmarks WHERE user_id = %s", (current_user.id,))
            bookmarked_games = {row["game_id"] for row in cursor.fetchall()}
            cursor.execute("SELECT mod_id FROM mod_bookmarks WHERE user_id = %s", (current_user.id,))
            bookmarked_mods = {row["mod_id"] for row in cursor.fetchall()}
        
        # Add bookmark status to results
        for game in games:
            game['is_bookmarked'] = game['id'] in bookmarked_games
        for mod in mods:
            mod['is_bookmarked'] = mod['id'] in bookmarked_mods
        
        conn.close()
        
        # Analytics tracking
        track("search", extra={"q": query, "n": len(games) + len(mods)})
        
        return jsonify({'games': games, 'mods': mods})
        
    except Exception:
        current_app.logger.exception("Search failed")
        return jsonify({"error": "Search failed"}), 500
