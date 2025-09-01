from __future__ import annotations
from flask import Blueprint, request, jsonify
from utilities.analytics import track
from flask import Blueprint, request, jsonify
from yourapp import csrf   # import the same csrf you created above

beacon_bp = Blueprint("beacon", __name__, url_prefix="/api")

@beacon_bp.post("/api/analytics/beacon")
def analytics_beacon():
    data = request.get_json(silent=True) or {}
    ev = data.get("event")
    if ev == "view_end":
        dwell = int(data.get("dwell_ms") or 0)
        track("view_end", extra={"dwell_ms": dwell})
    # ok even if we ignored anything else
    return jsonify(ok=True)
