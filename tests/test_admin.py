import csv
from io import BytesIO
from zipfile import ZipFile

from monitor.admin import DATASETS, overview
from monitor.web import create_app


def demo(folder):
    for filename, fields in DATASETS.items():
        with (folder / filename).open("w", newline="", encoding="utf8") as output:
            writer = csv.DictWriter(output, fields, extrasaction="ignore")
            writer.writeheader()
            for i, driver in enumerate(["D01", "D02", "D03", "D04", "D05", "D01", "D02"]):
                row = dict(Driver_ID=driver, Session_ID=f"S{i+1:02d}", Test_Mode=int(i == 5),
                           Start_Time=f"2026-01-0{i+1} 10:25:00", Duration_s=120,
                           Risky_Events=3, Events=4)
                if filename == "sessions.csv":
                    writer.writerow(row)
                else:
                    for second in range(4 if filename == "events.csv" else (20 if i == 4 else 120)):
                        behavior = "Normal" if second >= (i + 1) * 9 else ["Drowsy", "Distracted",
                            "Using Phone", "Eating", "Drinking"][second % 5]
                        writer.writerow(dict(row, Behavior=behavior))
            if filename != "sessions.csv":
                writer.writerow(dict(Driver_ID="D01", Session_ID="LIVE", Behavior="Normal"))
    app = create_app(None, data_dir=folder)
    client = app.test_client()
    client.post("/api/setup", json=dict(username="Demo Admin", email="admin@example.org", password="test passphrase"))
    for i, name in enumerate(["Maya Ali", "Omar Adel", "Jana Sami", "Youssef", "Layla"]):
        client.post("/api/accounts", json=dict(username=name, email=f"person{i}@example.org",
                    role="user", driver=f"D0{i+1}", password="test passphrase"))
    client.post("/api/accounts", json=dict(username="Samir", email="staff@example.org",
                role="employee", password="test passphrase"))
    return app, client


def test_admin_dashboard(tmp_path):
    app, admin = demo(tmp_path)
    response = admin.get("/admin")
    assert response.status_code == 200
    for label in ("Admin overview", "Risky behavior distribution", "Safety leaderboard", "Compare participants",
                  "Export data", "Maya Ali", "Search accounts"):
        assert label in response.text
    assert "password_hash" not in response.text
    summary = overview(app.extensions["monitor_controller"].history, [])
    assert summary["scored"] == 4 and summary["tests"] == 1
    assert summary["risky"] == 18 and summary["time"] == "12m 00s"
    assert sum(summary["samples"].values()) == 620
    assert sum(summary["events"].values()) == 24
    assert summary["people"][0]["driver"] == "D01"
    assert summary["people"][-1]["safety"] is None
    assert summary["people"][0]["drives"] == 1
    assert len(summary["people"][0]["sessions"]) == 2


def test_admin_csv_zip_and_permissions(tmp_path):
    app, admin = demo(tmp_path)
    assert admin.get("/admin/export/accounts.sqlite3").status_code == 404
    with admin.get("/admin/export/dataset.zip") as response:
        assert response.mimetype == "application/zip"
        with ZipFile(BytesIO(response.data)) as archive:
            assert set(archive.namelist()) == set(DATASETS)
            for name, fields in DATASETS.items():
                with admin.get("/admin/export/" + name) as individual:
                    assert individual.data == archive.read(name)
                    assert individual.headers["Content-Disposition"].startswith("attachment")
                    assert individual.text.splitlines()[0].split(",") == fields
                    assert "LIVE" not in individual.text
                    assert "S06" in individual.text
    visitor = app.test_client()
    assert visitor.get("/admin/export/dataset.zip").location == "/login"
    for email in ("person0@example.org", "staff@example.org"):
        assert visitor.post("/api/login", json=dict(email=email, password="test passphrase")).status_code == 200
        assert visitor.get("/admin").status_code == 403
        assert visitor.get("/admin/export/dataset.zip").status_code == 403
        assert visitor.get("/admin/export/samples.csv").status_code == 403
        visitor.post("/api/logout")


def test_empty_admin(tmp_path):
    app = create_app(None, data_dir=tmp_path)
    admin = app.test_client()
    admin.post("/api/setup", json=dict(username="Admin", email="admin@example.org", password="test passphrase"))
    assert "No eligible sessions" in admin.get("/admin").text
    with admin.get("/admin/export/sessions.csv") as response:
        assert len(response.text.splitlines()) == 1
