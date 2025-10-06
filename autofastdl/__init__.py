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
    import subprocess
    import shutil
    from datetime import datetime
    from pathlib import Path
    
    # Validate ownership
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT user_id, name, appid, workshop_item_id 
        FROM fastdl_projects WHERE id=%s
    """, (project_id,))
    proj = cur.fetchone()
    cur.close(); conn.close()
    
    if not proj or proj["user_id"] != current_user.id:
        abort(404)
    
    # Create build folder
    build_id = f"{project_id}_{int(datetime.now().timestamp())}"
    build_dir = f"/srv/leafmods_autofastdl/builds/{build_id}"
    raw_dir = f"{build_dir}/raw"
    os.makedirs(raw_dir, exist_ok=True)
    
    # Initialize log
    log_data = {
        "build_id": build_id,
        "project_id": project_id,
        "project_name": proj["name"],
        "appid": proj["appid"],
        "workshop_item_id": proj["workshop_item_id"],
        "started_at": datetime.now().isoformat(),
        "status": "downloading",
        "steps": []
    }
    
    log_path = f"{build_dir}/build.log.json"
    
    def update_log(step_name, status, details=""):
        log_data["steps"].append({
            "name": step_name,
            "status": status,
            "timestamp": datetime.now().isoformat(),
            "details": details
        })
        with open(log_path, "w") as f:
            json.dump(log_data, f, indent=2)
    
    update_log("init", "success", f"Created build directory: {build_dir}")
    
    # Download with SteamCMD (with retries)
    appid = proj["appid"]
    item_id = proj["workshop_item_id"]

    update_log("steamcmd_download", "started", f"Downloading workshop item {item_id}")

    max_retries = 3
    retry_delay = 5  # seconds

    for attempt in range(1, max_retries + 1):
        try:
            update_log("steamcmd_download", "running", f"Attempt {attempt}/{max_retries}")
            
            # Run SteamCMD
            cmd = [
                "/usr/games/steamcmd",
                "+login", "anonymous",
                "+workshop_download_item", str(appid), str(item_id),
                "+quit"
            ]
            
            # Set proper environment with full PATH
            env = os.environ.copy()
            env['PATH'] = '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games'
            
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=900,  # 15 minute timeout for large items
                env=env
            )
            
            # Log the output
            update_log("steamcmd_download", "completed", 
                    f"Attempt {attempt} - Return code: {result.returncode}\nStdout: {result.stdout[:500]}\nStderr: {result.stderr[:500]}")
            
            if result.returncode == 0:
            # Success! Break out of retry loop
                break
            else:
                if attempt < max_retries:
                    update_log("steamcmd_download", "retry", f"Attempt {attempt} failed, retrying in {retry_delay}s...")
                    import time
                    time.sleep(retry_delay)
                else:
                    log_data["status"] = "failed"
                    update_log("steamcmd_download", "failed", f"All {max_retries} attempts failed")
                    flash(f"Build failed after {max_retries} attempts! Check log at {log_path}", "danger")
                    return redirect(url_for("autofastdl.view_project", project_id=project_id))
        
    except subprocess.TimeoutExpired:
        if attempt < max_retries:
            update_log("steamcmd_download", "timeout", f"Attempt {attempt} timed out after 15 minutes, retrying...")
            import time
            time.sleep(retry_delay)
        else:
            log_data["status"] = "failed"
            update_log("steamcmd_download", "failed", f"Timed out after {max_retries} attempts")
            flash(f"Build timed out after {max_retries} attempts! Check log at {log_path}", "danger")
            return redirect(url_for("autofastdl.view_project", project_id=project_id))
        
        # Find and copy the downloaded file
        steam_workshop_path = Path.home() / ".local" / "share" / "Steam" / "steamapps" / "workshop" / "content" / str(appid) / str(item_id)
        
        if not steam_workshop_path.exists():
            log_data["status"] = "failed"
            update_log("copy_gma", "failed", f"Workshop path not found: {steam_workshop_path}")
            flash(f"Download succeeded but files not found at {steam_workshop_path}", "danger")
            return redirect(url_for("autofastdl.view_project", project_id=project_id))
        
        # Find .gma file (or copy entire directory if no .gma)
        gma_files = list(steam_workshop_path.glob("*.gma"))
        
        if gma_files:
            # Copy .gma file
            gma_src = gma_files[0]
            gma_dest = f"{raw_dir}/{item_id}.gma"
            shutil.copy2(gma_src, gma_dest)
            update_log("copy_gma", "success", f"Copied {gma_src.name} to {gma_dest}")
        else:
            # No .gma, copy entire directory
            for item in steam_workshop_path.iterdir():
                if item.is_file():
                    shutil.copy2(item, raw_dir)
                elif item.is_dir():
                    shutil.copytree(item, f"{raw_dir}/{item.name}", dirs_exist_ok=True)
            update_log("copy_files", "success", f"Copied all files from {steam_workshop_path}")
        
        # Success!
        log_data["status"] = "completed"
        update_log("build", "success", f"Build completed successfully")
        flash(f"Build {build_id} completed! Files in {raw_dir}", "success")
        
    except subprocess.TimeoutExpired:
        log_data["status"] = "failed"
        update_log("steamcmd_download", "failed", "SteamCMD timed out after 5 minutes")
        flash(f"Build timed out! Check log at {log_path}", "danger")
        
    except Exception as e:
        log_data["status"] = "failed"
        update_log("error", "failed", str(e))
        flash(f"Build error: {str(e)}", "danger")
    
    return redirect(url_for("autofastdl.view_project", project_id=project_id))
