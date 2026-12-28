"""Module 5 tests: matching formula, 'Not my item', 'I found this', and real AI models."""
import os
import shutil
from datetime import date, timedelta

import numpy as np

from models import Category, Item, Match, Message, Notification
from config import STATUS_OPEN, STATUS_MATCHED
from conftest import make_user, login, logout
import matching


def _unit(seed, size=16):
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(size).astype(np.float32)
    return v / np.linalg.norm(v)


def _add_item(app, user_id, item_type, title, cat_name="Keys", location="Library",
              days_ago=0, vec=None, with_img=False, image_file=None):
    with app.app_context():
        cat = Category.find_one(name=cat_name)
        img_name = None
        if image_file:
            img_name = os.path.basename(image_file)
            shutil.copy(image_file, os.path.join(app.config["UPLOAD_FOLDER"], img_name))
        it = Item(
            user_id=user_id, item_type=item_type, title=title,
            description=f"Details about {title}", category_id=cat.id,
            location=location, item_date=date.today() - timedelta(days=days_ago),
            image_path=img_name,
            secret_question="Q?" if item_type == "found" else None,
            secret_answer="A" if item_type == "found" else None,
            text_emb=matching.to_blob(vec) if vec is not None else None,
            clip_text_emb=matching.to_blob(vec) if vec is not None else None,
            img_emb=matching.to_blob(vec) if (vec is not None and with_img) else None,
        ).save()
        return it.id


def test_score_pair_handles_missing_photos_and_boosts(app):
    u1 = make_user(app, usn="1RV21CS001", email="a@college.edu.in")
    u2 = make_user(app, usn="1RV21CS002", email="b@college.edu.in")
    v = _unit(42)

    lid = _add_item(app, u1, "lost", "Blue bottle", location="Canteen", days_ago=0, vec=v, with_img=False)
    fid = _add_item(app, u2, "found", "Blue bottle", location="Canteen", days_ago=0, vec=v, with_img=False)
    with app.app_context():
        res = matching.score_pair(Item.get(lid), Item.get(fid))
        assert res["score"] == 100.0
        assert res["image_score"] is None
        assert "Same location: Canteen" in res["explanation"]
        assert "Same day" in res["explanation"]

    lid2 = _add_item(app, u1, "lost", "Wallet", location="Library", days_ago=10, vec=v, with_img=True)
    fid2 = _add_item(app, u2, "found", "Wallet", location="Hostel", days_ago=0, vec=v, with_img=True)
    with app.app_context():
        res2 = matching.score_pair(Item.get(lid2), Item.get(fid2))
        assert res2["image_score"] == 100.0
        assert "Photos look very similar" in res2["explanation"]

    # Colour conflict penalty & brand boost (using a realistic mid-similarity vector ~0.50)
    v_mid = _unit(7)
    v_sim = (0.48 * v_mid + 0.88 * _unit(9)).astype(np.float32)
    v_sim /= np.linalg.norm(v_sim)
    l_blue = _add_item(app, u1, "lost", "Blue Milton bottle", cat_name="Water Bottle", vec=v_mid)
    f_blue = _add_item(app, u2, "found", "Blue Milton bottle", cat_name="Water Bottle", vec=v_sim)
    f_red = _add_item(app, u2, "found", "Red Milton bottle", cat_name="Water Bottle", vec=v_sim)
    with app.app_context():
        s_same = matching.score_pair(Item.get(l_blue), Item.get(f_blue))
        s_diff = matching.score_pair(Item.get(l_blue), Item.get(f_red))
        assert s_same["score"] > s_diff["score"] + 10
        assert "Matching colour: blue" in s_same["explanation"]
        assert "Same brand: Milton" in s_same["explanation"]
        assert "Different colours mentioned" in s_diff["explanation"]


def test_not_my_item_hides_match_and_updates_status(client, app):
    u1 = make_user(app, usn="1RV21CS001", email="lost@college.edu.in")
    u2 = make_user(app, usn="1RV21CS002", email="found@college.edu.in")
    lid = _add_item(app, u1, "lost", "Black wallet")
    fid = _add_item(app, u2, "found", "Black wallet")

    with app.app_context():
        lost, found = Item.get(lid), Item.get(fid)
        lost.status = STATUS_MATCHED
        found.status = STATUS_MATCHED
        lost.save(); found.save()
        mid = Match(lost_item_id=lid, found_item_id=fid, score=85.0, explanation="Test match").save().id

    login(client, "lost@college.edu.in")
    assert b"Match hidden" in client.post(f"/matches/{mid}/hide", follow_redirects=True).data

    with app.app_context():
        m = Match.get(mid)
        assert m.hidden_by_lost is True
        assert m.hidden_by_found is False
        assert Item.get(lid).status == STATUS_OPEN
        assert Item.get(fid).status == STATUS_MATCHED


def test_found_this_alerts_owner(client, app, capsys):
    u1 = make_user(app, usn="1RV21CS001", email="owner@college.edu.in", name="Alice")
    u2 = make_user(app, usn="1RV21CS002", email="helper@college.edu.in", name="Bob")
    lid = _add_item(app, u1, "lost", "Silver watch")

    login(client, "owner@college.edu.in")
    assert client.post(f"/items/{lid}/found-this", data={"body": "I found it myself"}).status_code == 403

    logout(client)
    login(client, "helper@college.edu.in")
    r = client.post(f"/items/{lid}/found-this",
                    data={"body": "Found it near the main gate, kept with security."},
                    follow_redirects=True)
    assert b"Owner alerted" in r.data

    out = capsys.readouterr().out
    assert "[EMAIL - console mode]" in out
    assert "owner@college.edu.in" in out

    with app.app_context():
        assert Message.count(item_id=lid, sender_id=u2, receiver_id=u1) == 1
        assert Notification.count(user_id=u1) == 1


def test_real_ai_models_rank_matching_items_higher(app):
    app.config["ENABLE_AI"] = True
    u1 = make_user(app, usn="1RV21CS001", email="a@college.edu.in")
    u2 = make_user(app, usn="1RV21CS002", email="b@college.edu.in")

    samples = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "sample_images"))
    lid_bottle = _add_item(app, u1, "lost", "Blue stainless steel water bottle with white cap",
                           cat_name="Water Bottle", location="Canteen", days_ago=1,
                           image_file=os.path.join(samples, "lost_blue_bottle.jpg"))
    fid_bottle = _add_item(app, u2, "found", "Blue metal water bottle left on canteen table",
                           cat_name="Water Bottle", location="Canteen", days_ago=0,
                           image_file=os.path.join(samples, "found_blue_bottle.jpg"))
    fid_umbrella = _add_item(app, u2, "found", "Black foldable umbrella on auditorium seat",
                             cat_name="Other", location="Auditorium", days_ago=5,
                             image_file=os.path.join(samples, "found_umbrella.jpg"))
    lid_wallet = _add_item(app, u1, "lost", "Black leather bifold wallet",
                           cat_name="Wallet/Purse", location="Library", days_ago=0)
    fid_wallet = _add_item(app, u2, "found", "Dark black leather purse on library desk",
                           cat_name="Wallet/Purse", location="Library", days_ago=0,
                           image_file=os.path.join(samples, "found_black_wallet.jpg"))

    with app.app_context():
        with app.test_request_context():
            for iid in (lid_bottle, fid_bottle, fid_umbrella, lid_wallet, fid_wallet):
                matching.process_item(Item.get(iid))

        m_good = Match.find_one(lost_item_id=lid_bottle, found_item_id=fid_bottle)
        m_bad = Match.find_one(lost_item_id=lid_bottle, found_item_id=fid_umbrella)
        assert m_good is not None and m_good.score >= 75
        assert m_bad is None or m_good.score > m_bad.score + 25

        m_wallet = Match.find_one(lost_item_id=lid_wallet, found_item_id=fid_wallet)
        assert m_wallet is not None and m_wallet.score >= 70
