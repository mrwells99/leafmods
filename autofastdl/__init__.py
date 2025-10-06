from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from db import get_db_connection
from .games import APPID_BY_KEY

bp = Blueprint("autofastdl", __name__)

@bp.get("/autofastdl")
@login_required
def dashboard():
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
      SELECT id, name, game_key, appid, workshop_item_id, created_at
      FROM fastdl_projects
      WHERE user_id = %s
      ORDER BY created_at DESC
    """, (current_user.id,))
    projects = cur.fetchall()
    cur.close(); conn.close()
    return render_template("autofastdl.html", projects=projects)

@bp.post("/autofastdl")
@login_required
def create_project():
    name = (request.form.get("name") or "").strip()
    game_key = (request.form.get("game") or "").strip()
    item_id = (request.form.get("workshop_item_id") or "").strip()

    if not name or not game_key or game_key not in APPID_BY_KEY or not item_id:
        flash("Please fill all fields.", "danger")
        return redirect(url_for("autofastdl.dashboard"))

    appid = APPID_BY_KEY[game_key]

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
      INSERT INTO fastdl_projects (user_id, name, game_key, appid, workshop_item_id)
      VALUES (%s, %s, %s, %s, %s)
    """, (current_user.id, name, game_key, appid, item_id))
    conn.commit()
    project_id = cur.lastrowid
    cur.close(); conn.close()

    flash("Project created. Ready to build.", "success")
    return redirect(url_for("autofastdl.view_project", project_id=project_id))

@bp.get("/autofastdl/<int:project_id>")
@login_required
def view_project(project_id: int):
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
      SELECT id, user_id, name, game_key, appid, workshop_item_id, created_at
      FROM fastdl_projects WHERE id=%s LIMIT 1
    """, (project_id,))
    proj = cur.fetchone()
    cur.close(); conn.close()

    if not proj or proj["user_id"] != current_user.id:
        abort(404)

    # For Chunk 1, just show the details and a "Build Now" button (stub).
    return render_template("autofastdl_project.html", proj=proj)

@bp.post("/autofastdl/<int:project_id>/build")
@login_required
def build_project(project_id: int):
    import os
    import json
    from datetime import datetime
    
    # Validate ownership
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT user_id, name FROM fastdl_projects WHERE id=%s", (project_id,))
    row = cur.fetchone()
    cur.close(); conn.close()
    
    if not row or row["user_id"] != current_user.id:
        abort(404)
    
    # Create build folder
    build_id = f"{project_id}_{int(datetime.now().timestamp())}"
    build_dir = f"/srv/leafmods_autofastdl/builds/{build_id}"
    os.makedirs(build_dir, exist_ok=True)
    
    # Write JSON log
    log_data = {
        "build_id": build_id,
        "project_id": project_id,
        "project_name": row["name"],
        "started_at": datetime.now().isoformat(),
        "status": "initialized",
        "steps": []
    }
    
    log_path = f"{build_dir}/build.log.json"
    with open(log_path, "w") as f:
        json.dump(log_data, f, indent=2)
    
    flash(f"Build {build_id} created! Check {build_dir}", "success")
    return redirect(url_for("autofastdl.view_project", project_id=project_id))
