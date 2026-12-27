"""Modules 7 & 8 tests: claims, OTP handover & lockout, rollback, faculty visibility, admin tools."""
import io
from datetime import date

from PIL import Image

from models import Category, Item, Claim, User
from config import STATUS_OPEN, STATUS_CLAIMED, STATUS_RETURNED
from conftest import make_user, login, logout


def _setup_users_and_items(app):
    finder_id = make_user(app, usn="1RV21CS001", email="finder@college.edu.in", name="Finder")
    claimant_id = make_user(app, usn="1RV21CS002", email="owner@college.edu.in", name="Owner")
    other_id = make_user(app, usn="1RV21CS003", email="other@college.edu.in", name="Other")
    admin_id = make_user(app, usn="ADMIN001", email="admin@college.edu.in", name="Admin", role="admin")

    with app.app_context():
        cat = Category.find_one(name="Wallet/Purse")
        found = Item(
            user_id=finder_id, item_type="found", title="Black leather wallet",
            description="Found on library desk", category_id=cat.id,
            location="Library", item_date=date.today(), status=STATUS_OPEN,
            secret_question="What card is inside?", secret_answer="Metro card",
        ).save()
        lost = Item(
            user_id=claimant_id, item_type="lost", title="My black wallet",
            description="Lost in library", category_id=cat.id,
            location="Library", item_date=date.today(), status=STATUS_OPEN,
        ).save()
        return finder_id, claimant_id, other_id, admin_id, found.id, lost.id


def test_full_claim_approve_otp_handover_flow(client, app):
    finder_id, claimant_id, other_id, admin_id, fid, lid = _setup_users_and_items(app)

    login(client, "owner@college.edu.in")
    page = client.get(f"/items/{fid}/claim")
    assert b"What card is inside?" in page.data
    assert b"Metro card" not in page.data

    r = client.post(f"/items/{fid}/claim",
                    data={"answer": "Green metro card", "lost_item": lid},
                    follow_redirects=True)
    assert b"Claim submitted" in r.data
    with app.app_context():
        assert Item.get(fid).status == STATUS_CLAIMED
        cid = Claim.all()[0].id

    logout(client)
    login(client, "other@college.edu.in")
    assert b"already claimed" in client.get(f"/items/{fid}/claim", follow_redirects=True).data

    logout(client)
    login(client, "admin@college.edu.in")
    assert b"Claim approved" in client.post(f"/admin/claims/{cid}/approve",
                                            data={"admin_note": "Matches well"},
                                            follow_redirects=True).data
    with app.app_context():
        otp = Claim.get(cid).otp
        assert otp and len(otp) == 6
    assert otp.encode() not in client.get("/admin/claims?status=Approved").data

    logout(client)
    login(client, "owner@college.edu.in")
    assert otp.encode() in client.get("/claims").data

    logout(client)
    login(client, "other@college.edu.in")
    assert otp.encode() not in client.get("/claims").data

    logout(client)
    login(client, "admin@college.edu.in")
    assert b"Wrong OTP" in client.post(f"/admin/claims/{cid}/handover",
                                       data={"otp": "000000"}, follow_redirects=True).data

    assert b"Item marked as Returned" in client.post(f"/admin/claims/{cid}/handover",
                                                     data={"otp": otp}, follow_redirects=True).data
    with app.app_context():
        c = Claim.get(cid)
        assert c.status == "Completed"
        assert c.otp is None
        assert Item.get(fid).status == STATUS_RETURNED
        assert Item.get(lid).status == STATUS_RETURNED


def test_rejected_claim_rolls_back_status(client, app):
    _, _, _, _, fid, _ = _setup_users_and_items(app)

    login(client, "owner@college.edu.in")
    client.post(f"/items/{fid}/claim", data={"answer": "Wrong guess", "lost_item": 0})
    with app.app_context():
        assert Item.get(fid).status == STATUS_CLAIMED
        cid = Claim.all()[0].id

    logout(client)
    login(client, "admin@college.edu.in")
    assert b"Claim rejected" in client.post(f"/admin/claims/{cid}/reject",
                                            data={"admin_note": "Wrong answer"},
                                            follow_redirects=True).data
    with app.app_context():
        assert Claim.get(cid).status == "Rejected"
        assert Item.get(fid).status == STATUS_OPEN


def test_otp_lockout_and_regenerate(client, app):
    _, _, _, _, fid, _ = _setup_users_and_items(app)

    login(client, "owner@college.edu.in")
    client.post(f"/items/{fid}/claim", data={"answer": "Metro card", "lost_item": 0})
    with app.app_context():
        cid = Claim.all()[0].id

    logout(client)
    login(client, "admin@college.edu.in")
    client.post(f"/admin/claims/{cid}/approve")
    with app.app_context():
        real_otp = Claim.get(cid).otp
        bad_otp = "000000" if real_otp != "000000" else "999999"

    for _ in range(5):
        client.post(f"/admin/claims/{cid}/handover", data={"otp": bad_otp})

    assert b"OTP is locked" in client.post(f"/admin/claims/{cid}/handover",
                                           data={"otp": real_otp}, follow_redirects=True).data

    client.post(f"/admin/claims/{cid}/regenerate-otp")
    with app.app_context():
        new_otp = Claim.get(cid).otp
    assert b"Item marked as Returned" in client.post(f"/admin/claims/{cid}/handover",
                                                     data={"otp": new_otp}, follow_redirects=True).data


def test_admin_tools_and_role_enforcement(client, app):
    finder_id, claimant_id, _, _, fid, _ = _setup_users_and_items(app)

    login(client, "owner@college.edu.in")
    for path in ("/admin/", "/admin/claims", "/admin/items", "/admin/users", "/admin/categories"):
        assert client.get(path).status_code == 403

    logout(client)
    login(client, "admin@college.edu.in")
    assert b"Removed post" in client.post(f"/admin/items/{fid}/remove", follow_redirects=True).data
    with app.app_context():
        assert Item.get(fid).is_removed is True

    assert b"blocked" in client.post(f"/admin/users/{claimant_id}/toggle", follow_redirects=True).data
    with app.app_context():
        assert User.get(claimant_id).is_active is False

    assert b"Added category" in client.post("/admin/categories",
                                            data={"name": "Umbrella", "is_sensitive": False},
                                            follow_redirects=True).data
    with app.app_context():
        cat = Category.find_one(name="Umbrella")
        assert cat is not None
        cat_id = cat.id
    assert b"Deleted category" in client.post(f"/admin/categories/{cat_id}/delete",
                                              follow_redirects=True).data


def test_handed_over_to_faculty_visibility(client, app):
    praveen_id = make_user(app, usn="FAC-AIDS-01", email="praveen@college.edu.in", name="Praveen",
                           role="admin", designation="Faculty", department="AI-DS",
                           cabin="AI-DS Block, Cabin 201")
    make_user(app, usn="FAC-CSE-04", email="abhi@college.edu.in", name="Abhi",
              role="admin", designation="Faculty", department="CSE", cabin="CSE Block, Cabin 302")
    make_user(app, usn="ADMIN001", email="office@college.edu.in", name="Office", role="admin")
    make_user(app, usn="1RV21CS001", email="finder@college.edu.in", name="Finder")
    make_user(app, usn="1RV21CS002", email="claimant@college.edu.in", name="Claimant")
    make_user(app, usn="1RV21CS003", email="other@college.edu.in", name="Bystander")

    with app.app_context():
        cat_id = Category.find_one(name="Keys").id

    login(client, "finder@college.edu.in")
    form_page = client.get("/report/found").data
    assert b"Praveen (Faculty, AI-DS Dept)" in form_page
    assert b"Abhi (Faculty, CSE Dept)" in form_page
    assert b"Office" not in form_page

    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color=(20, 87, 92)).save(buf, format="PNG")
    buf.seek(0)
    r = client.post("/report/found", data={
        "title": "Lab Keys", "description": "Found two keys in AI-DS lab",
        "category": cat_id, "location": "CSE Block", "item_date": date.today().isoformat(),
        "handed_over_to": praveen_id, "secret_question": "Keychain colour?", "secret_answer": "Red",
        "photo": (buf, "k.png"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert b"Your found item was posted" in r.data
    with app.app_context():
        item_id = Item.all()[0].id

    logout(client)
    login(client, "other@college.edu.in")
    assert b"Praveen" not in client.get(f"/items/{item_id}").data

    logout(client)
    login(client, "claimant@college.edu.in")
    claim_page = client.get(f"/items/{item_id}/claim").data
    assert b"Praveen" in claim_page and b"AI-DS Block, Cabin 201" in claim_page
    assert b"praveen@college.edu.in" not in claim_page
    client.post(f"/items/{item_id}/claim", data={"answer": "Red", "lost_item": 0})
    my_claims_page = client.get("/claims").data
    assert b"Praveen" in my_claims_page and b"AI-DS Block, Cabin 201" in my_claims_page
    with app.app_context():
        claim_id = Claim.all()[0].id

    logout(client)
    login(client, "abhi@college.edu.in")
    assert b"Lab Keys" not in client.get("/admin/claims").data
    assert client.post(f"/admin/claims/{claim_id}/approve").status_code == 403

    logout(client)
    login(client, "praveen@college.edu.in")
    assert b"Lab Keys" in client.get("/admin/claims").data
    assert b"Claim approved" in client.post(f"/admin/claims/{claim_id}/approve", follow_redirects=True).data
