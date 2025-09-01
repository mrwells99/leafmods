# admin/analytics_bp.py
from __future__ import annotations
from flask import Blueprint, jsonify, request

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
    """
    Returns recent analytics events (raw rows) with optional filters:
      ?uploader_id=&mod_id=&game_id=&event_type=&limit=
    Notes:
      - DB column is `type` (reserved), so we backtick it and alias as event_type.
      - If your referrer column is named ref_host, we alias it back as referrer.
    """
    from db import get_db_connection

    uploader_id = _param_int("uploader_id")
    mod_id      = _param_int("mod_id")
    game_id     = _param_int("game_id")
    event_type  = request.args.get("event_type") or None
    limit       = _param_int("limit") or 100

    where  = []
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
        # real column is `type`
        where.append("`type` = %s")
        params.append(event_type)

    # If your column is ref_host, select it and alias as referrer for the API response.
    sql = (
        "SELECT ts, `type` AS event_type, user_id, mod_id, game_id, "
        "       COALESCE(ref_host, referrer) AS referrer "
        "FROM analytics_events"
    )
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY ts DESC LIMIT %s"
    params.append(limit)

    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        try:
            cur.execute(sql, params)
            rows = cur.fetchall()
        finally:
            cur.close()
    return jsonify(rows)
