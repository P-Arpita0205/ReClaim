"""Module 2 tests: registration rules, login, roles, blocked users, CSRF, dept approval."""
import os
import tempfile

from app import create_app
from models import User
from conftest import make_user, login, logout


def register(client, **overrides):
    data = {"name": "Bob Kumar", "usn": "1rv21cs002", "email": "Bob@College.edu.in",
            "phone": "9876543210", "password": "Secret123", "confirm": "Secret123",
            "department": "CSE"}
    data.update(overrides)
    return client.post("/register", data=data, follow_redirects=True)


def test_register_creates_student(client, app):
    r = register(client, role="admin")
    assert b"Account created" in r.data
    with app.app_context():
        u = User.find_one(usn="1RV21CS002")
        assert u is not None
        assert u.email == "bob@college.edu.in"
        assert u.role == "student"


def test_register_rejects_wrong_domain_and_usn(client, app):
    r = register(client, email="bob@gmail.com")
    assert b"college e-mail" in r.data
    r = register(client, usn="ABC")
    assert b"Invalid USN" in r.data
    r = register(client, password="short", confirm="short")
    assert b"at least 8 characters" in r.data
    with app.app_context():
        assert User.count() == 0


def test_register_duplicate_usn(client, app):
    make_user(app, usn="1RV21CS002", email="other@college.edu.in")
    r = register(client)
    assert b"already registered" in r.data


def test_login_logout(client, app):
    make_user(app)
    r = login(client, password="wrong")
    assert b"Invalid e-mail or password" in r.data
    r_redir = client.post("/login", data={"email": "alice@college.edu.in", "password": "Password@1"})
    assert r_redir.status_code == 302 and r_redir.headers["Location"].endswith("/dashboard")
    r = client.get("/dashboard")
    assert r.status_code == 200 and b"Welcome back," in r.data
    r = client.get("/profile")
    assert r.status_code == 200 and b"1RV21CS001" in r.data
    logout(client)
    assert client.get("/profile").status_code == 302


def test_blocked_user_cannot_login(client, app):
    uid = make_user(app)
    with app.app_context():
        u = User.get(uid)
        u.is_active = False
        u.save()
    assert b"blocked" in login(client).data


def test_open_redirect_blocked(client, app):
    make_user(app)
    r = client.post("/login?next=https://evil.com", data={
        "email": "alice@college.edu.in", "password": "Password@1"})
    assert "evil.com" not in r.headers["Location"]


def test_profile_update_and_password_change(client, app):
    make_user(app)
    login(client)
    r = client.post("/profile", data={"name": "Alice R", "phone": "9123456780",
                                      "current_password": "bad", "new_password": "NewPass123"},
                    follow_redirects=True)
    assert b"Current password is incorrect" in r.data
    r = client.post("/profile", data={"name": "Alice R", "phone": "9123456780",
                                      "current_password": "Password@1", "new_password": "NewPass123"},
                    follow_redirects=True)
    assert b"Profile updated" in r.data
    logout(client)
    assert b"Welcome" in login(client, password="NewPass123").data


def test_csrf_is_enforced():
    tmp = tempfile.mkdtemp()
    app = create_app({"TESTING": True, "USE_LOCAL_STORE": True, "INSTANCE_DIR": tmp,
                      "UPLOAD_FOLDER": os.path.join(tmp, "uploads"), "ENABLE_AI": False})
    r = app.test_client().post("/login", data={"email": "a@college.edu.in", "password": "x"})
    assert r.status_code == 400


def test_student_signup_requires_respective_faculty_admin_approval(client, app):
    make_user(app, usn="FAC-CSE-04", email="abhi@college.edu.in", name="Abhi",
              password="Admin@123", role="admin", designation="Faculty", department="CSE")
    make_user(app, usn="FAC-AIDS-01", email="praveen@college.edu.in", name="Praveen",
              password="Admin@123", role="admin", designation="Faculty", department="AI-DS")

    r = register(client, department="CSE")
    assert b"Waiting for Abhi (CSE Dept) to approve" in r.data
    assert b"pending approval" in login(client, "bob@college.edu.in", "Secret123").data

    with app.app_context():
        bob_id = User.find_one(email="bob@college.edu.in").id

    login(client, "praveen@college.edu.in", "Admin@123")
    assert client.post(f"/admin/users/{bob_id}/approve").status_code == 403
    assert client.post(f"/admin/users/{bob_id}/toggle").status_code == 403
    assert b"bob@college.edu.in" not in client.get("/admin/users").data
    logout(client)

    login(client, "abhi@college.edu.in", "Admin@123")
    notes = client.get("/api/notifications/latest").get_json()
    assert any("1RV21CS002" in n["text"] for n in notes)
    assert b"Approved registration" in client.post(f"/admin/users/{bob_id}/approve",
                                                   follow_redirects=True).data
    assert b"bob@college.edu.in" in client.get("/admin/users").data
    assert b"praveen@college.edu.in" not in client.get("/admin/users").data
    logout(client)

    assert b"Welcome, Bob" in login(client, "bob@college.edu.in", "Secret123").data
