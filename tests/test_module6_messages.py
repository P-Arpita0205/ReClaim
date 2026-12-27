"""Module 6 tests: private in-app messaging and notifications."""
from datetime import date

from models import Category, Item, Notification
from conftest import make_user, login, logout


def test_messaging_privacy_and_notifications(client, app):
    u1 = make_user(app, usn="1RV21CS001", email="owner@college.edu.in", name="Alice", phone="9876543210")
    u2 = make_user(app, usn="1RV21CS002", email="finder@college.edu.in", name="Bob", phone="9123456789")
    u3 = make_user(app, usn="1RV21CS003", email="snooper@college.edu.in", name="Eve")

    with app.app_context():
        cat = Category.all()[0]
        iid = Item(user_id=u1, item_type="lost", title="Casio calculator",
                   description="Lost in ECE block", category_id=cat.id,
                   location="ECE Block", item_date=date.today()).save().id

    login(client, "finder@college.edu.in")
    r = client.post(f"/messages/{iid}/{u1}", data={"body": "I think I have your calculator!"},
                    follow_redirects=True)
    assert r.status_code == 200
    assert b"I think I have your calculator!" in r.data
    assert b"9876543210" not in r.data

    logout(client)
    login(client, "owner@college.edu.in")
    with app.app_context():
        assert Notification.count(user_id=u1, is_read=False) == 1
    assert b"I think I have your calculator!" in client.get("/messages").data
    assert b"9123456789" not in client.get(f"/messages/{iid}/{u2}").data

    logout(client)
    login(client, "snooper@college.edu.in")
    assert client.get(f"/messages/{iid}/{u2}").status_code == 403
    assert b"I think I have your calculator!" not in client.get(f"/messages/{iid}/{u1}").data
