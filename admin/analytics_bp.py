# admin/analytics_bp.py
from __future__ import annotations
from flask import Blueprint, jsonify, request, render_template, abort
from flask_login import login_required, current_user

analytics_bp = Blueprint("analytics_bp", __name__)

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

# ---------- PAGE ROUTE (HTML) ----------
@analytics_bp.get("/admin/analytics")
@login_required
def admin_analytics_page():
    _admin_only()
    from db import get_db_connection
    # games for the dropdown
    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        cur.execute("SELECT id, name FROM games ORDER BY name")
        games = cur.fetchall()
        cur.close()
    return render_template("admin_analytics.html", games=games)

# ---------- JSON: RAW EVENTS (moved) ----------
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
        where.append("`type` = %s")  # real column is `type`
        params.append(event_type)

    sql = (
        "SELECT ts, `type` AS event_type, user_id, mod_id, game_id, "
        "       ref_host AS referrer "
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
        start = date.fromisoformat(s)
        end = date.fromisoformat(e)

    game_id = _param_int("game_id")
    mod_id  = _param_int("mod_id")

    where = ["DATE(ts) BETWEEN %s AND %s"]
    params = [start, end]
    if game_id: where.append("COALESCE(game_id,0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(mod_id,0)  = %s"); params.append(mod_id)
    where_sql = " AND ".join(where)

    sql = f"""
      SELECT
        COUNT(DISTINCT CONCAT(DATE(ts), ':', COALESCE(user_id, CONCAT('ip:', HEX(ip_hash))))) AS dau,
        SUM(`type`='view')     AS views,
        SUM(`type`='download') AS downloads,
        SUM(`type`='signup')   AS signups,
        SUM(`type`='upload')   AS uploads
      FROM analytics_events
      WHERE {where_sql}
    """
    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        cur.execute(sql, params)
        row = cur.fetchone() or {}
        cur.close()

    views = int(row.get("views") or 0)
    dls   = int(row.get("downloads") or 0)
    ctr   = (dls / views) if views else 0.0

    return jsonify({
        "dau": int(row.get("dau") or 0),
        "views": views,
        "downloads": dls,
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
        start = date.fromisoformat(s)
        end = date.fromisoformat(e)

    game_id = _param_int("game_id")
    mod_id  = _param_int("mod_id")

    where = ["DATE(ts) BETWEEN %s AND %s"]
    params = [start, end]
    if game_id: where.append("COALESCE(game_id,0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(mod_id,0)  = %s"); params.append(mod_id)
    where_sql = " AND ".join(where)

    sql = f"""
      SELECT
        DATE(ts) AS day,
        SUM(`type`='view')     AS views,
        SUM(`type`='download') AS downloads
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
        start = date.fromisoformat(s)
        end = date.fromisoformat(e)

    game_id = _param_int("game_id")
    mod_id  = _param_int("mod_id")

    where = ["DATE(ae.ts) BETWEEN %s AND %s"]
    params = [start, end]
    if game_id: where.append("COALESCE(ae.game_id,0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(ae.mod_id,0)  = %s"); params.append(mod_id)
    where_sql = " AND ".join(where)

    sql = f"""
      SELECT
        ae.mod_id,
        m.title,
        SUM(ae.`type`='view')     AS views,
        SUM(ae.`type`='download') AS downloads,
        CASE WHEN SUM(ae.`type`='view')=0 THEN 0
             ELSE SUM(ae.`type`='download')/SUM(ae.`type`='view')
        END AS ctr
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
        start = date.fromisoformat(s)
        end = date.fromisoformat(e)

    game_id = _param_int("game_id")
    mod_id  = _param_int("mod_id")

    where = ["DATE(ts) BETWEEN %s AND %s", "`type`='download'"]
    params = [start, end]
    if game_id: where.append("COALESCE(game_id,0) = %s"); params.append(game_id)
    if mod_id:  where.append("COALESCE(mod_id,0)  = %s"); params.append(mod_id)
    where_sql = " AND ".join(where)

    sql = f"""
      SELECT
        NULLIF(ref_host,'') AS host,
        COUNT(*) AS downloads
      FROM analytics_events
      WHERE {where_sql}
      GROUP BY NULLIF(ref_host,'')
      ORDER BY downloads DESC
      LIMIT 25
    """
    with get_db_connection() as cn:
        cur = cn.cursor(dictionary=True)
        cur.execute(sql, params)
        rows = cur.fetchall()
        cur.close()
    return jsonify(rows)
