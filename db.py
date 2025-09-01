import os
import mysql.connector

DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_USER = os.getenv("DB_USER", "leafmods")
DB_PASS = os.getenv("DB_PASS", "")
DB_NAME = os.getenv("DB_NAME", "leafmods")
DB_PORT = int(os.getenv("DB_PORT", "3306"))

def get_db_connection():
    """Returns a new MySQL database connection."""
    return mysql.connector.connect(
        host=DB_HOST,
        user=DB_USER,
        password=DB_PASS,
        database=DB_NAME,
        port=DB_PORT,
    )

def _get_db():
    """Alias for get_db_connection, used by your track function."""
    return get_db_connection()
