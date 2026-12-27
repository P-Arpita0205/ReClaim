"""Module 1 tests: app factory, Firestore store, default categories, password hashing."""
from models import Category, User
from config import DEFAULT_CATEGORIES
from conftest import make_user


def test_tables_and_default_categories(app):
    with app.app_context():
        assert Category.count() == len(DEFAULT_CATEGORIES)
        id_card = Category.find_one(name="ID Card")
        assert id_card.is_sensitive is True
        assert Category.find_one(name="Keys").is_sensitive is False


def test_password_is_hashed(app):
    uid = make_user(app)
    with app.app_context():
        u = User.get(uid)
        assert u.password_hash != "Password@1"
        assert u.check_password("Password@1")
        assert not u.check_password("wrong")
        assert u.role == "student" and not u.is_admin


def test_home_page_loads(client):
    r = client.get("/")
    assert r.status_code == 200
    assert b"Lost it? ReClaim it." in r.data


def test_404_page(client):
    r = client.get("/no-such-page")
    assert r.status_code == 404
