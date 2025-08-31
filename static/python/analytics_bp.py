# admin/analytics_bp.py
from __future__ import annotations
from flask import Blueprint, request, render_template, jsonify, abort
from flask_login import login_required, current_user
from datetime import datetime, timedelta
from mysql.connector import connect

analytics_bp = Blueprint("analytics_admin", __name__, url_prefix="/admin/analytics")

def _db(app):
    return connect(**app.config["DB_CFG"])

def _require_admin():
    if not (current_user.is_authenticated and getattr(current_user, "is_admin", False)):
        abort(403)

def _parse_dates():
    # default last 30 days
    end = request.args.get("end")
    start = request.args.get("start")
    if end:
        endd = datetime.strptime(end, "%Y-%m-%d").date()
    else:
        endd = datetime.utcnow().date()
    if start:
        startd = datetime.strptime(start, "%Y-%m-%d").date()
    else:
        startd = endd - timedelta(days=29)
    return startd, endd

def _param_int(name):
    v = request.args.get(name)
    try:
        return int(v) if v is not None and v != "" else None
    except:
        return None

@analytics_bp.get("/")
@login_required
def page():
    _require_admin()
    # preload games/modders for filters if you like (else fetch via an API)
    return render_template("admin_analytics.html")

@analytics_bp.get("/summary")
@login_required
def summary():
    _require_admin()
    startd, endd = _parse_dates()
    mod_id = _param_int("mod_id")
    game_id = _param_int("game_id")
    uploader_id = _param_int("uploader_id")

    metrics = {"dau":0, "views":0, "downloads":0, "ctr":0.0, "signups":0, "uploads":0}
    where = "day BETWEEN %s AND %s"
    params = [startd, endd]

    # Sitewide basics (no dims)
    with _db(current_app := summary.__globals__['current_app']) as cn, cn.cursor() as cur:
        cur.execute(f"""
          SELECT metric, SUM(value) FROM analytics_daily
          WHERE {where} AND metric IN ('dau','signups','uploads')
          GROUP BY metric
        """, params)
        for m, v in cur.fetchall():
            if m == b'dau' or m == 'dau': metrics["dau"] += int(v)
            if m == b'signups' or m == 'signups': metrics["signups"] += int(v)
            if m == b'uploads' or m == 'uploads': metrics["uploads"] += int(v)

        # Views/Downloads filtered by dimensions if provided
        def sum_metric(metric, dim_table, dim_col, dim_val):
            if not dim_val: 
                # Unfiltered sitewide by metric
                cur.execute(f"SELECT SUM(value) FROM analytics_daily WHERE {where} AND metric=%s", params+[metric])
            else:
                cur.execute(f"SELECT SUM(value) FROM analytics_daily WHERE {where} AND metric=%s AND dim1=%s", params+[metric, str(dim_val)])
            r = cur.fetchone()
            return int(r[0] or 0)

        if mod_id:
            v = sum_metric("views_mod", None, None, mod_id)
            d = sum_metric("downloads_mod", None, None, mod_id)
        elif game_id:
            v = sum_metric("views_game", None, None, game_id)
            d = sum_metric("downloads_game", None, None, game_id)
        else:
            # sum across all mods/games
            cur.execute(f"SELECT SUM(value) FROM analytics_daily WHERE {where} AND metric IN ('views_mod','views_game')", params)
            v = int((cur.fetchone()[0] or 0))
            cur.execute(f"SELECT SUM(value) FROM analytics_daily WHERE {where} AND metric IN ('downloads_mod','downloads_game')", params)
            d = int((cur.fetchone()[0] or 0))

    metrics["views"] = v
    metrics["downloads"] = d
    metrics["ctr"] = (d / v) if v else 0.0
    return jsonify(metrics)

@analytics_bp.get("/timeseries")
@login_required
def timeseries():
    _require_admin()
    startd, endd = _parse_dates()
    mod_id = _param_int("mod_id")
    game_id = _param_int("game_id")

    rows = []
    with _db(current_app := timeseries.__globals__['current_app']) as cn, cn.cursor(dictionary=True) as cur:
        if mod_id:
            cur.execute("""
              SELECT day,
                SUM(CASE WHEN metric='views_mod' THEN value ELSE 0 END) AS views,
                SUM(CASE WHEN metric='downloads_mod' THEN value ELSE 0 END) AS downloads
              FROM analytics_daily
              WHERE day BETWEEN %s AND %s AND dim1=%s AND metric IN ('views_mod','downloads_mod')
              GROUP BY day ORDER BY day
            """, (startd, endd, str(mod_id)))
        elif game_id:
            cur.execute("""
              SELECT day,
                SUM(CASE WHEN metric='views_game' THEN value ELSE 0 END) AS views,
                SUM(CASE WHEN metric='downloads_game' THEN value ELSE 0 END) AS downloads
              FROM analytics_daily
              WHERE day BETWEEN %s AND %s AND dim1=%s AND metric IN ('views_game','downloads_game')
              GROUP BY day ORDER BY day
            """, (startd, endd, str(game_id)))
        else:
            cur.execute("""
              SELECT day,
                SUM(CASE WHEN metric IN ('views_mod','views_game') THEN value ELSE 0 END) AS views,
                SUM(CASE WHEN metric IN ('downloads_mod','downloads_game') THEN value ELSE 0 END) AS downloads
              FROM analytics_daily
              WHERE day BETWEEN %s AND %s
              GROUP BY day ORDER BY day
            """, (startd, endd))
        for r in cur.fetchall():
            rows.append({"day": r["day"].isoformat(), "views": int(r["views"] or 0), "downloads": int(r["downloads"] or 0)})
    return jsonify(rows)

@analytics_bp.get("/top-mods")
@login_required
def top_mods():
    _require_admin()
    startd, endd = _parse_dates()
    game_id = _param_int("game_id")

    with _db(current_app := top_mods.__globals__['current_app']) as cn, cn.cursor(dictionary=True) as cur:
        if game_id:
            cur.execute("""
              SELECT m.id AS mod_id, m.title,
                SUM(CASE WHEN ad.metric='views_mod' THEN ad.value ELSE 0 END) AS views,
                SUM(CASE WHEN ad.metric='downloads_mod' THEN ad.value ELSE 0 END) AS downloads
              FROM analytics_daily ad
              JOIN mods m ON m.id = CAST(ad.dim1 AS SIGNED)
              WHERE ad.day BETWEEN %s AND %s AND ad.metric IN ('views_mod','downloads_mod') AND m.game_id=%s
              GROUP BY m.id, m.title
              ORDER BY downloads DESC, views DESC
              LIMIT 50
            """, (startd, endd, game_id))
        else:
            cur.execute("""
              SELECT m.id AS mod_id, m.title,
                SUM(CASE WHEN ad.metric='views_mod' THEN ad.value ELSE 0 END) AS views,
                SUM(CASE WHEN ad.metric='downloads_mod' THEN ad.value ELSE 0 END) AS downloads
              FROM analytics_daily ad
              JOIN mods m ON m.id = CAST(ad.dim1 AS SIGNED)
              WHERE ad.day BETWEEN %s AND %s AND ad.metric IN ('views_mod','downloads_mod')
              GROUP BY m.id, m.title
              ORDER BY downloads DESC, views DESC
              LIMIT 50
            """, (startd, endd))
        out = []
        for r in cur.fetchall():
            v = int(r["views"] or 0); d = int(r["downloads"] or 0)
            ctr = (d / v) if v else 0.0
            out.append({"mod_id": r["mod_id"], "title": r["title"], "views": v, "downloads": d, "ctr": round(ctr, 4)})
    return jsonify(out)

@analytics_bp.get("/referrers")
@login_required
def referrers():
    _require_admin()
    startd, endd = _parse_dates()
    mod_id = _param_int("mod_id")

    with _db(current_app := referrers.__globals__['current_app']) as cn, cn.cursor(dictionary=True) as cur:
        if mod_id:
            # If you want referrers per mod, you can build that in raw events or a separate rollup.
            # For v1: sitewide referrer downloads.
            pass
        cur.execute("""
          SELECT dim1 AS host, SUM(value) AS downloads
          FROM analytics_daily
          WHERE day BETWEEN %s AND %s AND metric='downloads_ref_host'
          GROUP BY dim1 ORDER BY downloads DESC LIMIT 50
        """, (startd, endd))
        out = [{"host": r["host"], "downloads": int(r["downloads"] or 0)} for r in cur.fetchall()]
    return jsonify(out)
