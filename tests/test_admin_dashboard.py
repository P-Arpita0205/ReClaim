"""Admin dashboard: renders with real data, scoped for faculty, empty-state safe, and secured."""
from datetime import date

from models import Category, Item, Claim, User
from conftest import make_user, login, logout


def _admin(app, **kw):
    return make_user(app, usn="FAC-CSE-04", email="abhi@college.edu.in", name="Abhi",
                     password="Admin@123", role="admin", designation="Faculty",
                     department="CSE", **kw)


def test_dashboard_empty_state_renders(client, app):
    _admin(app)
    login(client, "abhi@college.edu.in", "Admin@123")
    r = client.get("/admin/")
    assert r.status_code == 200
    assert b"Welcome back," in r.data and b"Administrator." in r.data
    assert b"Needs your attention" in r.data
    assert b"No activity in the last 14 days" in r.data   # no fabricated chart data


def test_dashboard_shows_real_counts_and_chart_data(client, app):
    abhi = _admin(app)
    stu = make_user(app, usn="1RV21CS001", email="s@college.edu.in", name="Stu", department="CSE")
    make_user(app, usn="1RV21CS002", email="p@college.edu.in", name="Pending", department="CSE", is_approved=False)
    with app.app_context():
        cat = Category.find_one(name="Keys").id
        lost = Item(user_id=stu, item_type="lost", title="Keys A", description="d" * 12,
                    category_id=cat, location="Library", item_date=date.today()).save()
        found = Item(user_id=stu, item_type="found", title="Keys B", description="d" * 12,
                     category_id=cat, location="Library", item_date=date.today(),
                     handed_over_to_id=abhi).save()
        Claim(found_item_id=found.id, claimant_id=stu, answer="x", status="Pending").save()

    login(client, "abhi@college.edu.in", "Admin@123")
    html = client.get("/admin/").data
    assert b'"lostFound": {"data": [1, 1]' in html or b'"data": [1, 1]' in html
    assert b"Review 1 pending claim" in html       # real CTA count
    assert b"Student approvals" in html


def test_dashboard_still_admin_only(client, app):
    make_user(app, usn="1RV21CS009", email="x@college.edu.in")
    login(client, "x@college.edu.in")
    assert client.get("/admin/").status_code == 403
