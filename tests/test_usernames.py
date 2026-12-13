import sqlite3
from contextlib import closing

from monitor.accounts import initialize_accounts
from monitor.web import create_app


def test_legacy_account_names_are_backfilled_only_once(tmp_path):
    path = tmp_path / "accounts.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE accounts(id INTEGER PRIMARY KEY, email TEXT, password_hash TEXT, driver TEXT)")
        db.executemany("INSERT INTO accounts VALUES (?,?,?,?)", [
            (1, "janedoe@example.org", "hash1", "D01"),
            (2, "alex.smith@example.org", "hash2", "D02"),
        ])
    initialize_accounts(path, {1: "Jane Doe"})
    initialize_accounts(path, {1: "Should not overwrite"})
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT username,password_hash,driver FROM accounts ORDER BY id").fetchall() == [
            ("Jane Doe", "hash1", "D01"), ("Alex Smith", "hash2", "D02")]


def test_names_required_on_creation_only(tmp_path):
    app = create_app(None, data_dir=tmp_path)
    admin, user = app.test_client(), app.test_client()
    login = {"email": "person@example.org", "password": "a long passphrase"}
    assert admin.post("/api/setup", json=login).status_code == 400
    assert admin.post("/api/setup", json=login | {"email": "admin@example.org", "username": "Alex"}).status_code == 200
    assert admin.post("/api/accounts", json=login | {"role": "employee"}).status_code == 400
    assert b'name="username"' in user.get("/register").data
    assert b'name="username"' not in user.get("/login").data
    for name in ["", "   ", "1234", "x" * 81, 123]:
        assert user.post("/api/register", json=login | {"username": name}).status_code == 400
    assert user.post("/api/register", json=login | {"username": "  نور   علي  "}).status_code == 200
    assert user.post("/api/logout").status_code == 200
    assert user.post("/api/login", json=login).status_code == 200
    assert "نور علي" in user.get("/user").get_data(as_text=True)
    assert "نور علي" in admin.get("/admin").get_data(as_text=True)
    assert admin.post("/api/accounts", json=login | {
        "email": "another@example.org", "role": "employee", "username": "Alex"}).status_code == 201
