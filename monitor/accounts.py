"""Local web accounts. Only an administrator can link an account to a driver."""
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from flask import abort, g, jsonify, redirect, render_template, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash

from monitor.admin import export_dataset, overview
from monitor.personal_stats import dashboard
from monitor.employee import session_catalog

ROLES = ("user", "employee", "admin")


def initialize_accounts(path, names=None):
    """Upgrade older databases in place without changing account IDs or sign-in details."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS accounts(
            id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
            role TEXT NOT NULL, driver TEXT UNIQUE, enabled INTEGER DEFAULT 1,
            failures INTEGER DEFAULT 0, retry_after REAL DEFAULT 0, token TEXT,
            username TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS session_reviews(
            session_id TEXT, driver TEXT, started TEXT, reviewed TEXT, reviewer INTEGER,
            PRIMARY KEY(session_id, driver, started))""")
        if "username" not in {row[1] for row in db.execute("PRAGMA table_info(accounts)")}:
            db.execute("ALTER TABLE accounts ADD COLUMN username TEXT NOT NULL DEFAULT ''")
        rows = db.execute("SELECT id,email FROM accounts WHERE trim(username) = ''").fetchall()
        for uid, email in rows:
            local = email.partition("@")[0]
            fallback = re.sub(r"[._-]+", " ", local).strip().title() or local
            username = (names or {}).get(uid, fallback)
            db.execute("UPDATE accounts SET username=? WHERE id=?", (username, uid))


def install_accounts(app, data_dir, controller, default_camera=0):
    history = controller.history
    path = Path(data_dir) / "accounts.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    app.config.update(SECRET_KEY=secrets.token_bytes(32), SESSION_COOKIE_SAMESITE="Strict",
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_NAME="driver_monitor",
                      PERMANENT_SESSION_LIFETIME=8 * 3600, SESSION_REFRESH_EACH_REQUEST=False)
    initialize_accounts(path)

    def database():
        if "db" not in g:
            g.db = sqlite3.connect(path)
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.context_processor
    def driver_display_names():
        account = getattr(g, "account", None)
        names = {}
        if account:
            if account["role"] == "user":
                names = {account["driver"]: account["username"]}
            else:
                names = dict(database().execute(
                    "SELECT driver,username FROM accounts WHERE driver IS NOT NULL"))
        return {"driver_names": names}

    @app.teardown_appcontext
    def close_db(_error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def first_run():
        return database().execute("SELECT 1 FROM accounts LIMIT 1").fetchone() is None

    def active(token):
        return database().execute(
            "SELECT id,username,email,role,driver FROM accounts WHERE token=? AND enabled=1",
            (token,)).fetchone()

    @app.before_request
    def authorize():
        if request.endpoint in ("static", "login", "setup", "signin", "register", "signup", None):
            return
        g.account = active(session.get("token"))
        if not g.account:
            if request.path.startswith("/api/") or request.endpoint == "video_feed":
                return jsonify(error="Please sign in again."), 401
            return redirect("/login")
        role = g.account["role"]
        if request.endpoint in ("home", "logout"):
            return
        if role == "admin":
            return
        if role == "user" and request.endpoint in {
            "personal", "recording", "start", "stop", "status", "video_feed", "command",
        }:
            return
        if role == "employee" and request.endpoint in {
            "staff_catalog", "staff_recording", "staff_review",
            "index", "status", "history", "session_detail", "registered_drivers",
            "stats_results", "stats_run", "video_feed",
        }:
            return
        abort(403)

    @app.get("/")
    def home():
        return redirect("/" + g.account["role"])

    @app.get("/login")
    def login():
        if active(session.get("token")):
            return redirect("/")
        return render_template("account.html", setup=first_run(), page="login")

    @app.get("/register")
    def register():
        if first_run() or active(session.get("token")):
            return redirect("/")
        return render_template("account.html", page="login", signup=True)

    def credentials():
        fields = request.get_json(silent=True)
        if not isinstance(fields, dict) or not all(isinstance(v, str) for v in fields.values()):
            abort(400)
        email = fields.get("email", "").strip().lower()
        password = fields.get("password", "")
        if (len(email) > 254 or not re.fullmatch(
                r"[a-z0-9_%+-]+(?:\.[a-z0-9_%+-]+)*@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", email)):
            abort(400, "Enter a valid email address.")
        minimum = 1 if request.endpoint == "signin" else 12
        if not minimum <= len(password) <= 128 or not password.strip():
            abort(400, "Enter your password." if minimum == 1 else "Use 12 to 128 characters for your password.")
        return email, password, fields

    @app.errorhandler(400)
    @app.errorhandler(403)
    def invalid(error):
        return jsonify(error=error.description), error.code

    def authenticate(db, uid):
        session.clear()
        session.permanent = True
        session["token"] = secrets.token_urlsafe(32)
        db.execute("UPDATE accounts SET token=?, failures=0, retry_after=0 WHERE id=?",
                   (session["token"], uid))
        return jsonify(next="/")

    def new_driver_id():
        while True:
            driver = "D-" + secrets.token_hex(4).upper()
            if (not history.list_sessions(limit=1, driver=driver)["total"]
                    and not database().execute("SELECT 1 FROM accounts WHERE driver=?", (driver,)).fetchone()):
                return driver

    @app.post("/api/register", endpoint="signup")
    @app.post("/api/setup")
    @app.post("/api/accounts", endpoint="add_account")
    def setup():
        email, password, fields = credentials()
        initial = request.endpoint == "setup"
        signup = request.endpoint == "signup"
        if signup and (first_run() or active(session.get("token"))):
            abort(403)
        username = " ".join(fields.get("username", "").split())
        if not username or len(username) > 80 or not username.isprintable() or not any(c.isalpha() for c in username):
            abort(400, "Enter your name using at least one letter and up to 80 characters.")
        role = "user" if signup else "admin" if initial else fields.get("role")
        if role not in ROLES:
            abort(400, "Choose an account role.")
        driver = fields.get("driver", "").strip() if role == "user" else None
        if signup:
            # Never let a visitor claim another driver's saved sessions.
            driver = new_driver_id()
        if role == "user" and (not driver or len(driver) > 40):
            abort(400, "Enter the driver's exact ID.")
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            if initial and not first_run():
                return jsonify(error="Setup is complete. Sign in instead."), 409
            try:
                row = db.execute("INSERT INTO accounts(username,email,password_hash,role,driver) VALUES(?,?,?,?,?)",
                                 (username, email, generate_password_hash(password, method="scrypt"), role, driver))
            except sqlite3.IntegrityError:
                return jsonify(error="This email or driver ID is already assigned."), 409
            return authenticate(db, row.lastrowid) if initial or signup else (jsonify(next="/admin"), 201)

    @app.post("/api/login")
    def signin():
        email, password, _ = credentials()
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM accounts WHERE email=?", (email,)).fetchone()
            if row and row["retry_after"] > time.time():
                return jsonify(error="Too many attempts. Try again in one minute."), 429
            if row and row["enabled"] and check_password_hash(row["password_hash"], password):
                return authenticate(db, row["id"])
            if row:
                failures = (row["failures"] + 1) % 5
                db.execute("UPDATE accounts SET failures=?, retry_after=? WHERE id=?",
                           (failures, 0 if failures else time.time() + 60, row["id"]))
            return jsonify(error="Email or password is incorrect."), 401

    @app.post("/api/logout")
    def logout():
        if g.account["role"] == "user":
            controller.stop(owner=g.account["id"], if_active=True)
        with database() as db:
            db.execute("UPDATE accounts SET token=NULL WHERE token=?", (session["token"],))
        session.clear()
        return jsonify(next="/login")

    @app.get("/admin")
    def admin():
        rows = database().execute("SELECT id,username,email,role,driver,enabled FROM accounts ORDER BY username COLLATE NOCASE,email")
        accounts = rows.fetchall()
        return render_template("account.html", page="admin", accounts=accounts, roles=ROLES,
                               report=overview(history, accounts))

    @app.get("/admin/export/<filename>")
    def admin_export(filename):
        return export_dataset(history, filename)

    @app.post("/api/accounts/<int:uid>/role")
    def edit_role(uid):
        fields = request.get_json(silent=True)
        if not isinstance(fields, dict) or fields.get("role") not in ROLES:
            abort(400, "Choose a valid role.")
        if uid == g.account["id"]:
            abort(400, "Another administrator must change your role.")
        role = fields["role"]
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            # A concurrent role edit may have revoked the acting admin's session.
            actor = active(session.get("token"))
            if not actor or actor["role"] != "admin":
                abort(403)
            row = db.execute("SELECT role,driver FROM accounts WHERE id=?", (uid,)).fetchone()
            if not row:
                return jsonify(error="Account not found."), 404
            if role == row["role"]:
                return jsonify(next="/admin")
            if controller.monitoring(uid):
                return jsonify(error="Wait for this user's drive to finish before changing roles."), 409
            # Keep the personal ID reserved even while this account has a staff role.
            driver = row["driver"]
            if role == "user" and not driver:
                driver = new_driver_id()
            db.execute("UPDATE accounts SET role=?, driver=?, token=NULL WHERE id=?", (role, driver, uid))
        return jsonify(next="/admin")

    @app.post("/api/accounts/<int:uid>/toggle")
    def toggle_account(uid):
        with database() as db:
            changed = db.execute("UPDATE accounts SET enabled=1-enabled,token=NULL WHERE id=? AND id<>?",
                                 (uid, g.account["id"]))
            if not changed.rowcount:
                abort(400, "Choose another account.")
        return jsonify(next="/admin")

    @app.get("/api/employee/sessions")
    def staff_catalog():
        return jsonify(session_catalog(history, database()))

    @app.get("/employee/recordings/<session_id>")
    def staff_recording(session_id):
        path = history.recording_for(session_id, request.args.get("driver"))
        if not path or not path.is_file():
            abort(404)
        return send_file(path, mimetype="video/webm", conditional=True)

    @app.post("/api/employee/review/<session_id>")
    def staff_review(session_id):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("reviewed"), bool):
            abort(400)
        with history.lock:
            rows = history.list_sessions(limit=None)["items"]
            row = next((r for r in rows if r["Session_ID"] == session_id), None)
            if not row or row["Start_Time"] != data.get("start"):
                abort(404)
            key = session_id, row["Driver_ID"], row["Start_Time"]
            with database() as db:
                if data["reviewed"]:
                    db.execute("INSERT OR REPLACE INTO session_reviews VALUES (?,?,?,?,?)",
                               (*key, time.strftime("%Y-%m-%d %H:%M:%S"), g.account["id"]))
                else:
                    db.execute("DELETE FROM session_reviews WHERE session_id=? AND driver=? AND started=?", key)
        return jsonify(ok=True)

    @app.get("/user/recordings/<session_id>")
    def recording(session_id):
        if g.account["role"] != "user":
            abort(403)
        path = history.recording_for(session_id, g.account["driver"])
        if not path or not path.is_file():
            abort(404)
        return send_file(path, mimetype="video/webm", conditional=True,
                         download_name=f"{session_id}.webm")

    @app.get("/user")
    def personal():
        if g.account["role"] != "user":
            abort(403)
        page = max(1, request.args.get("page", 1, type=int))
        drives, stats = dashboard(history, g.account["driver"], page)
        return render_template("account.html", page="user", drives=drives, stats=stats, number=page,
                               monitoring=controller.monitoring(g.account["id"]), default_camera=default_camera)

    return active
