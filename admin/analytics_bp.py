# admin/analytics_bp.py
from __future__ import annotations
from flask import Blueprint, jsonify, request, render_template, abort
from flask_login import login_required, current_user

analytics_bp = Blueprint("analytics_bp", __name__)

# ---------- helpers ----------
def _param_int(name: str):
    val = request.args.get(name)
    if val is None or val == "":
        return None
    try:
        return int(val)
    except ValueError:
        return None

def _admin_only():
    if not current_user.is_authenticated or not getattr(current_user, "is_admin", False):
        abort(403)

_COLMAP = None  # cached at first use: {'type': 'event_type' or '`type`', 'ref': 'referrer' or 'ref_host'}

def _get_colmap():
    """
    Detect actual column names in `analytics_events` so we work across staging/prod.
    - 'type' vs 'event_type'
    - 'ref_host' vs 'referrer'
    We backtick `type` because it's reserved.
    """
    global _COLMAP
    if _COLMAP is not None:
        return _COLMAP

    from db import get_db_connection
    with get_db_connection() as cn:
        cur = cn.cursor()
        cur.execute("""
            SELECT COLUMN_NAME
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'analytics_events'
        """)
        cols = {row[0] for row in cur.fetchall()}
        cur.close()

    type_col = None
    if 'type' in cols:
        type_col = "`type`"     # reserved word, backtick it
    elif 'event_type' in cols:
        type_col = "event_type"

    ref_col = None
    if 'ref_host' in cols:
        ref_col = "ref_host"
    elif 'referrer' in cols:
        ref_col = "referrer"

    _COLMAP = {'type': type_col, 'ref': ref_col}
    return _COLMAP

def col(name: str, alias: str | None = None) -> str:
    """
    Render a column reference for SQL, optionally qualifying with a table alias.
    name: 'type' or 'ref' (logical names keyed in _COLMAP)
    """
    mapping = _get_colmap()
    c = mapping.get(name)
    if c is None:
        return "NULL"
    return f"{alias}.{c}" if alias else c

# ---------- PAGE ROUTE (HTML) ----------
@analytics_bp.get("/admin/analytics")
@login_required
def admin_analytics_page():
    _admin_only()
    from db import get_db_connection
    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        cur.execute("SELECT id, name FROM games ORDER BY name")
        games = cur.fetchall()
        cur.close()
    return render_template("admin_analytics.html", games=games)

# ---------- JSON: RAW EVENTS ----------
@analytics_bp.get("/admin/analytics/events")
@login_required
def analytics_events():
    _admin_only()
    from db import get_db_connection

    uploader_id = _param_int("uploader_id")
    mod_id      = _param_int("mod_id")
    game_id     = _param_int("game_id")
    event_type  = request.args.get("event_type") or None
    limit       = _param_int("limit") or 100

    where, params = [], []
    if uploader_id is not None:
        where.append("user_id = %s"); params.append(uploader_id)
    if mod_id is not None:
        where.append("mod_id = %s"); params.append(mod_id)
    if game_id is not None:
        where.append("game_id = %s"); params.append(game_id)
    if event_type is not None and _get_colmap()['type'] is not None:
        where.append(f"{col('type')} = %s"); params.append(event_type)

    sql = (
        f"SELECT ts, {col('type')} AS event_type, user_id, mod_id, game_id, "
        f"       {col('ref')} AS referrer "
        "FROM analytics_events"
    )
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY ts DESC LIMIT %s"
    params.append(limit)

    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        cur.execute(sql, params)
        rows = cur.fetchall()
        cur.close()
    return jsonify(rows)

# ---------- JSON: SUMMARY ----------
@analytics_bp.get("/admin/analytics/summary")
@login_required
def analytics_summary():
    _admin_only()
    from db import get_db_connection
    from datetime import date, timedelta

    s = request.args.get("start")
    e = request.args.get("end")
    if not s or not e:
        end = date.today()
        start = end - timedelta(days=29)
    else:
        start = date.fromisoformat(s); end = date.fromisoformat(e)

    game_id = _param_int("game_id")
    mod_id  = _param_int("mod_id")

    where, params = ["DATE(ts) BETWEEN %s AND %s"], [start, end]
    if game_id: where.append("COALESCE(game_id,0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(mod_id,0)  = %s"); params.append(mod_id)
    where_sql = " AND ".join(where)

    # Build SUMs using detected 'type' column
    t = col('type')
    views = f"SUM({t}='view')" if t != "NULL" else "0"
    dls   = f"SUM({t}='download')" if t != "NULL" else "0"
    su    = f"SUM({t}='signup')" if t != "NULL" else "0"
    up    = f"SUM({t}='upload')" if t != "NULL" else "0"

    sql = f"""
      SELECT
        COUNT(DISTINCT CONCAT(DATE(ts), ':', COALESCE(user_id, CONCAT('ip:', HEX(ip_hash))))) AS dau,
        {views}     AS views,
        {dls}       AS downloads,
        {su}        AS signups,
        {up}        AS uploads
      FROM analytics_events
      WHERE {where_sql}
    """

    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        cur.execute(sql, params)
        row = cur.fetchone() or {}
        cur.close()

    v = int(row.get("views") or 0)
    dl = int(row.get("downloads") or 0)
    ctr = (dl / v) if v else 0.0

    return jsonify({
        "dau": int(row.get("dau") or 0),
        "views": v,
        "downloads": dl,
        "ctr": ctr,
        "signups": int(row.get("signups") or 0),
        "uploads": int(row.get("uploads") or 0),
    })

# ---------- JSON: TIMESERIES ----------
@analytics_bp.get("/admin/analytics/timeseries")
@login_required
def analytics_timeseries():
    _admin_only()
    from db import get_db_connection
    from datetime import date, timedelta

    s = request.args.get("start")
    e = request.args.get("end")
    if not s or not e:
        end = date.today()
        start = end - timedelta(days=29)
    else:
        start = date.fromisoformat(s); end = date.fromisoformat(e)

    game_id = _param_int("game_id")
    mod_id  = _param_int("mod_id")

    where, params = ["DATE(ts) BETWEEN %s AND %s"], [start, end]
    if game_id: where.append("COALESCE(game_id,0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(mod_id,0)  = %s"); params.append(mod_id)
    where_sql = " AND ".join(where)

    t = col('type')
    views = f"SUM({t}='view')" if t != "NULL" else "0"
    dls   = f"SUM({t}='download')" if t != "NULL" else "0"

    sql = f"""
      SELECT
        DATE(ts) AS day,
        {views} AS views,
        {dls}   AS downloads
      FROM analytics_events
      WHERE {where_sql}
      GROUP BY DATE(ts)
      ORDER BY day
    """

    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        cur.execute(sql, params)
        rows = cur.fetchall()
        cur.close()
    return jsonify(rows)

# ---------- JSON: TOP MODS ----------
@analytics_bp.get("/admin/analytics/top-mods")
@login_required
def analytics_top_mods():
    _admin_only()
    from db import get_db_connection
    from datetime import date, timedelta

    s = request.args.get("start")
    e = request.args.get("end")
    if not s or not e:
        end = date.today()
        start = end - timedelta(days=29)
    else:
        start = date.fromisoformat(s); end = date.fromisoformat(e)

    game_id = _param_int("game_id")
    mod_id  = _param_int("mod_id")

    where, params = ["DATE(ae.ts) BETWEEN %s AND %s"], [start, end]
    if game_id: where.append("COALESCE(ae.game_id,0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(ae.mod_id,0)  = %s"); params.append(mod_id)
    where_sql = " AND ".join(where)

    t_ae = col('type', alias='ae')  # qualified with table alias
    views = f"SUM({t_ae}='view')" if t_ae != "NULL" else "0"
    dls   = f"SUM({t_ae}='download')" if t_ae != "NULL" else "0"
    ctr   = f"CASE WHEN {views}=0 THEN 0 ELSE {dls}/{views} END"

    sql = f"""
      SELECT
        ae.mod_id,
        m.title,
        {views} AS views,
        {dls}   AS downloads,
        {ctr}   AS ctr
      FROM analytics_events ae
      JOIN mods m ON m.id = ae.mod_id
      WHERE {where_sql} AND ae.mod_id IS NOT NULL
      GROUP BY ae.mod_id
      ORDER BY downloads DESC
      LIMIT 25
    """

    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        cur.execute(sql, params)
        rows = cur.fetchall()
        cur.close()
    return jsonify(rows)

# ---------- JSON: REFERRERS ----------
@analytics_bp.get("/admin/analytics/referrers")
@login_required
def analytics_referrers():
    _admin_only()
    from db import get_db_connection
    from datetime import date, timedelta

    s = request.args.get("start")
    e = request.args.get("end")
    if not s or not e:
        end = date.today()
        start = end - timedelta(days=29)
    else:
        start = date.fromisoformat(s); end = date.fromisoformat(e)

    game_id = _param_int("game_id")
    mod_id  = _param_int("mod_id")

    where, params = ["DATE(ts) BETWEEN %s AND %s"], [start, end]
    if game_id: where.append("COALESCE(game_id,0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(mod_id,0)  = %s"); params.append(mod_id)

    # Only count downloads if we have a type column; otherwise return 0s
    t = col('type')
    type_filter = f"{t}='download'" if t != "NULL" else "1=0"
    where.append(type_filter)
    where_sql = " AND ".join(where)

    refc = col('ref')
    host_expr = f"NULLIF({refc},'')" if refc != "NULL" else "NULL"

    sql = f"""
      SELECT
        {host_expr} AS host,
        COUNT(*) AS downloads
      FROM analytics_events
      WHERE {where_sql}
      GROUP BY {host_expr}
      ORDER BY downloads DESC
      LIMIT 25
    """

    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        cur.execute(sql, params)
        rows = cur.fetchall()
        cur.close()
    return jsonify(rows)
