# /var/www/leafmods/current/utilities/analytics.py

import mysql.connector
from datetime import datetime

def track(event_type, user_id=None, sid_hash=None, mod_id=None, game_id=None,
          referrer=None, ua_hash=None, ip_hash=None, extra=None, cn=None):
    """
    Insert a tracking event into analytics_events.
    cn: optional MySQL connection (reuse if you have one, else new connection)
    """

    if cn is None:
        cn = mysql.connector.connect(
            user="flaskuser",      # or your DB user
            password="SuperSaiyan99+",
            host="127.0.0.1",
            database="kushmods_db"
        )

    cur = cn.cursor()
    cur.execute("""
        INSERT INTO analytics_events
          (ts, event_type, user_id, sid_hash, mod_id, game_id, referrer, ua_hash, ip_hash, extra)
        VALUES
          (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (
        datetime.utcnow(), event_type, user_id, sid_hash, mod_id,
        game_id, referrer, ua_hash, ip_hash, extra
    ))
    cn.commit()
    cur.close()
    if cn and cn.is_connected():
        cn.close()
