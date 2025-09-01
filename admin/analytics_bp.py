# admin/analytics_bp.py
from __future__ import annotations
from flask import Blueprint, jsonify, request
from db import get_db_connection

analytics_bp = Blueprint("analytics_bp", __name__)

def _param_int(name: str):
    val = request.args.get(name)
    if val is None or val == "":
        return None
    try:
        return int(val)
    except ValueError:
        return None

@analytics_bp.get("/admin/analytics")
def analytics_query():
    uploader_id = _param_int("uploader_id")
    mod_id = _param_int("mod_id")
    game_id = _param_int("game_id")
    event_type = request.args.get("event_type") or None
    limit = _param_int("limit") or 100

    where = []
    params = []
    if uploader_id is not None:
        where.append("user_id = %s")
        params.append(uploader_id)
    if mod_id is not None:
        where.append("mod_id = %s")
        params.append(mod_id)
    if game_id is not None:
        where.append("game_id = %s")
        params.append(game_id)
    if event_type is not None:
        where.append("event_type = %s")
        params.append(event_type)

    sql = (
        "SELECT ts, event_type, user_id, mod_id, game_id, referrer "
        "FROM analytics_events"
    )
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY ts DESC LIMIT %s"
    params.append(limit)

    # FIXED: no stray indent; open connection, then cursor
    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        try:
            cur.execute(sql, params)
            rows = cur.fetchall()
        finally:
            cur.close()

    return jsonify(rows)
