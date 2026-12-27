"""
seed_sample_data.py - Populate ReClaim (Firestore + Cloudinary) with demo data.

Usage:
    python seed_sample_data.py
"""
import io
import os
from datetime import date, timedelta

from PIL import Image

from app import create_app
from models import User, Category, Item, Claim, Message
from config import STATUS_CLAIMED
from cloud_media import upload_image_bytes
from seed_admin import seed_default_accounts
import matching

SAMPLES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample_images")


def _upload_sample(sample_filename):
    if not sample_filename:
        return None, None
    src = os.path.join(SAMPLES_DIR, sample_filename)
    if not os.path.exists(src):
        return None, None
    with Image.open(src) as img:
        img = img.convert("RGB")
        img.thumbnail((1024, 1024))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
    return upload_image_bytes(buf.getvalue())


def main():
    app = create_app()
    with app.app_context():
        seed_default_accounts()
        if Item.count() > 0:
            print("Items already exist in store. Skipping demo items.")
            return

        users = {u.usn: u for u in User.all()}
        cats = {c.name: c.id for c in Category.all()}
        today = date.today()

        demo_items = [
            dict(usn="1RV21CS001", item_type="lost",
                 title="Blue stainless-steel water bottle",
                 description="Matte blue insulated steel water bottle with a white loop cap left near canteen tables.",
                 cat="Water Bottle", location="Canteen", days_ago=1, img="lost_blue_bottle.jpg"),
            dict(usn="1RV21EC012", item_type="found",
                 title="Blue metal water bottle with white cap",
                 description="Found a blue stainless-steel water bottle standing on a table in the canteen.",
                 cat="Water Bottle", location="Canteen", days_ago=0, img="found_blue_bottle.jpg",
                 handed="FAC-AIML-02", q="Is there a small scratch near the bottom?", a="Small scratch near the base"),
            dict(usn="1RV21ME025", item_type="lost",
                 title="Black leather bifold wallet",
                 description="Lost my black leather wallet while studying on the 2nd floor of the library.",
                 cat="Wallet/Purse", location="Library", days_ago=1, img=None),
            dict(usn="1RV21IS018", item_type="found",
                 title="Dark black leather wallet on library desk",
                 description="Found a black bifold leather purse lying on a wooden study table in the library.",
                 cat="Wallet/Purse", location="Library", days_ago=0, img="found_black_wallet.jpg",
                 handed="FAC-AIDS-01", q="Which transit card is inside the wallet?", a="Namma Metro card"),
            dict(usn="1RV21EC012", item_type="found",
                 title="College Student ID Card",
                 description="Found a student ID card on the corridor floor near the Main Block stairs.",
                 cat="ID Card", location="Main Block", days_ago=0, img="found_id_card.jpg",
                 handed="FAC-CSE-04", q="What is the department and last 3 digits of the USN?", a="CSE 042"),
        ]

        created = []
        for d in demo_items:
            ref, pub = _upload_sample(d["img"])
            it = Item(
                user_id=users[d["usn"]].id,
                item_type=d["item_type"],
                title=d["title"],
                description=d["description"],
                category_id=cats[d["cat"]],
                location=d["location"],
                item_date=today - timedelta(days=d["days_ago"]),
                image_path=ref,
                image_public_id=pub,
                secret_question=d.get("q"),
                secret_answer=d.get("a"),
                handed_over_to_id=users[d["handed"]].id if d.get("handed") else None,
            ).save()
            created.append(it)

        print(f"Created {len(created)} items. Running AI matching...")
        with app.test_request_context():
            for it in created:
                matching.process_item(it)
        print("Sample data ready!")


if __name__ == "__main__":
    main()
