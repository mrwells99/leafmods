# admin/analytics_bp.py
 from __future__ import annotations
 from flask import Blueprint, jsonify, request, current_app
-from mysql.connector import connect
 from db import get_db_connection
 
 analytics_bp = Blueprint("analytics_bp", __name__)
@@
     sql = "SELECT ts, event_type, user_id, mod_id, game_id, referrer FROM analytics_events"
     if where:
         sql += " WHERE " + " AND ".join(where)
     sql += " ORDER BY ts DESC LIMIT %s"
     params.append(limit)
-
-        with get_db_connection() as cn, cn.cursor(dictionary=True) as cur:
-        cur.execute(sql, params)
-        rows = cur.fetchall()
+    with get_db_connection() as cn, cn.cursor(dictionary=True) as cur:
+        cur.execute(sql, params)
+        rows = cur.fetchall()
 
     return jsonify(rows)
