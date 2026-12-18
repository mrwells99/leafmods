from contextlib import closing, contextmanager

import os
import mysql.connector

DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_USER = os.getenv("DB_USER", "flaskuser")
DB_PASS = os.getenv("DB_PASS", "")
DB_NAME = os.getenv("DB_NAME", "kushmods_db")

def get_db_connection():
    return mysql.connector.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASS,
        database=DB_NAME,
    )


@contextmanager
def get_db():
    """Yield a connection and dictionary cursor, leaving commits to the caller."""
    with closing(get_db_connection()) as conn:
        with closing(conn.cursor(dictionary=True)) as cursor:
            try:
                yield conn, cursor
            finally:
                # A fetchone() can leave rows unread on an unbuffered cursor.
                if conn.unread_result:
                    conn.consume_results()
