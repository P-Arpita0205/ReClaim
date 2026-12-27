"""Module 4 tests: report lost/found, image validation, search/filter, sensitive photo privacy."""
import io
from datetime import date, timedelta

from PIL import Image

from models import Category, Item
from conftest import make_user, login, logout


def make_test_image(color=(20, 87, 92)):
    buf = io.BytesIO()
    Image.new("RGB", (60, 60), color=color).save(buf, format="PNG")
    buf.seek(0)
    return buf


def cat_id(app, name):
    with app.app_context():
        return Category.find_one(name=name).id


def test_report_lost_without_photo_and_found_requires_photo(client, app):
    make_user(app)
    login(client)
    cid = cat_id(app, "Keys")

    r = client.post("/report/lost", data={
        "title": "Hostel room keys",
        "description": "Two silver keys on a small blue ring",
        "category": cid, "location": "Hostel", "item_date": date.today().isoformat(),
    }, follow_redirects=True)
    assert b"Your lost item was posted" in r.data

    r = client.post("/report/found", data={
        "title": "Silver keys",
        "description": "Found two keys near hostel stairs",
        "category": cid, "location": "Hostel", "item_date": date.today().isoformat(),
        "secret_question": "What colour is the ring?", "secret_answer": "Blue",
    }, follow_redirects=True)
    assert b"A photo is required for found items" in r.data

    r = client.post("/report/found", data={
        "title": "Silver keys",
        "description": "Found two keys near hostel stairs",
        "category": cid, "location": "Hostel", "item_date": date.today().isoformat(),
        "secret_question": "What colour is the ring?", "secret_answer": "Blue",
        "photo": (make_test_image(), "keys.png"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert b"Your found item was posted" in r.data


def test_invalid_image_and_future_date_rejected(client, app):
    make_user(app)
    login(client)
    cid = cat_id(app, "Bags")

    r = client.post("/report/found", data={
        "title": "Black bag",
        "description": "Found a black backpack near canteen",
        "category": cid, "location": "Canteen", "item_date": date.today().isoformat(),
        "secret_question": "Brand name?", "secret_answer": "Wildcraft",
        "photo": (io.BytesIO(b"not really an image"), "fake.jpg"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert b"not a valid image" in r.data

    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    r = client.post("/report/lost", data={
        "title": "Future item",
        "description": "This should fail validation cleanly",
        "category": cid, "location": "Canteen", "item_date": tomorrow,
    }, follow_redirects=True)
    assert b"cannot be in the future" in r.data


def test_sensitive_photo_hidden_from_other_students(client, app):
    make_user(app, usn="1RV21CS001", email="finder@college.edu.in", name="Finder")
    make_user(app, usn="1RV21CS002", email="other@college.edu.in", name="Other")
    make_user(app, usn="ADMIN001", email="admin@college.edu.in", name="Admin", role="admin")
    id_cat = cat_id(app, "ID Card")

    login(client, "finder@college.edu.in")
    client.post("/report/found", data={
        "title": "Student ID Card",
        "description": "Found a college ID card outside the library",
        "category": id_cat, "location": "Library", "item_date": date.today().isoformat(),
        "secret_question": "Last 3 digits of USN?", "secret_answer": "045",
        "photo": (make_test_image(), "id.png"),
    }, content_type="multipart/form-data", follow_redirects=True)

    with app.app_context():
        item_id = Item.all()[0].id

    assert client.get(f"/image/{item_id}").status_code == 200
    assert b"045" in client.get(f"/items/{item_id}").data

    logout(client)
    login(client, "other@college.edu.in")
    assert client.get(f"/image/{item_id}").status_code == 403
    detail = client.get(f"/items/{item_id}").data
    assert b"Photo hidden for privacy" in detail
    assert b"045" not in detail

    logout(client)
    login(client, "admin@college.edu.in")
    assert client.get(f"/image/{item_id}").status_code == 200
    assert b"045" in client.get(f"/items/{item_id}").data


def test_search_and_filters(client, app):
    make_user(app)
    login(client)
    cid_wallet = cat_id(app, "Wallet/Purse")
    cid_bottle = cat_id(app, "Water Bottle")

    client.post("/report/lost", data={
        "title": "Brown leather wallet", "description": "Lost near library entrance",
        "category": cid_wallet, "location": "Library", "item_date": date.today().isoformat(),
    })
    client.post("/report/lost", data={
        "title": "Blue steel bottle", "description": "Left on canteen table",
        "category": cid_bottle, "location": "Canteen", "item_date": date.today().isoformat(),
    })

    r = client.get("/items?q=wallet")
    assert b"Brown leather wallet" in r.data and b"Blue steel bottle" not in r.data

    r = client.get(f"/items?location=Canteen&category={cid_bottle}")
    assert b"Blue steel bottle" in r.data and b"Brown leather wallet" not in r.data


def test_edit_and_delete_owner_only(client, app):
    make_user(app, usn="1RV21CS001", email="owner@college.edu.in")
    make_user(app, usn="1RV21CS002", email="other@college.edu.in")
    cid = cat_id(app, "Keys")

    login(client, "owner@college.edu.in")
    client.post("/report/lost", data={
        "title": "Bike keys", "description": "Black Honda key with tag",
        "category": cid, "location": "Parking", "item_date": date.today().isoformat(),
    })
    with app.app_context():
        item_id = Item.all()[0].id

    logout(client)
    login(client, "other@college.edu.in")
    assert client.get(f"/items/{item_id}/edit").status_code == 403
    assert client.post(f"/items/{item_id}/delete").status_code == 403

    logout(client)
    login(client, "owner@college.edu.in")
    r = client.post(f"/items/{item_id}/delete", follow_redirects=True)
    assert b"post was deleted" in r.data
