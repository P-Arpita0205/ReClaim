"""
conftest.py - Shared pytest fixtures (uses in-memory Firestore-compatible store).
"""
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app          # noqa: E402
from models import User             # noqa: E402


@pytest.fixture
def app():
    tmp = tempfile.mkdtemp()
    app = create_app({
        "TESTING": True,
        "USE_LOCAL_STORE": True,
        "WTF_CSRF_ENABLED": False,
        "INSTANCE_DIR": tmp,
        "UPLOAD_FOLDER": os.path.join(tmp, "uploads"),
        "ENABLE_AI": False,
        "MAIL_SERVER": "",
    })
    yield app


@pytest.fixture
def client(app):
    return app.test_client()


def make_user(app, usn="1RV21CS001", email="alice@college.edu.in", name="Alice",
              password="Password@1", role="student", phone=None,
              department=None, designation=None, cabin=None, is_approved=True):
    with app.app_context():
        u = User(name=name, usn=usn, email=email, role=role, phone=phone,
                 department=department, designation=designation, cabin=cabin,
                 is_approved=is_approved)
        u.set_password(password)
        u.save()
        return u.id


def login(client, email="alice@college.edu.in", password="Password@1"):
    return client.post("/login", data={"email": email, "password": password},
                       follow_redirects=True)


def logout(client):
    return client.post("/logout", follow_redirects=True)
