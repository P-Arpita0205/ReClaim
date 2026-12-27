"""
models.py - Firestore document models for ReClaim.

Collections stored in Firebase Cloud Firestore:
  users, categories, items, matches, claims, messages, notifications

Each class provides simple, readable helpers:
  Model.get(id), Model.all(), Model.find(**filters), Model.find_one(**filters),
  obj.save(), obj.delete()
"""
from datetime import datetime

from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from config import STATUS_OPEN
from firestore_db import get_store


def now():
    """Current local time."""
    return datetime.now()


class BaseDoc:
    collection = ""
    fields = ()

    def __init__(self, **kwargs):
        self.id = kwargs.get("id")
        for f in self.fields:
            if f in kwargs:
                setattr(self, f, kwargs[f])

    def to_dict(self):
        data = {"id": self.id}
        for f in self.fields:
            data[f] = getattr(self, f, None)
        return data

    def save(self):
        store = get_store()
        if self.id is None:
            self.id = store.next_id(self.collection)
        if hasattr(self, "created_at") and self.created_at is None:
            self.created_at = now()
        store.set(self.collection, self.id, self.to_dict())
        return self

    def delete(self):
        if self.id is not None:
            get_store().delete(self.collection, self.id)

    @classmethod
    def get(cls, doc_id):
        if doc_id is None:
            return None
        data = get_store().get(cls.collection, int(doc_id))
        return cls(**data) if data else None

    @classmethod
    def all(cls):
        return [cls(**d) for d in get_store().all(cls.collection)]

    @classmethod
    def find(cls, **filters):
        rows = []
        for obj in cls.all():
            if all(getattr(obj, k, None) == v for k, v in filters.items()):
                rows.append(obj)
        return rows

    @classmethod
    def find_one(cls, **filters):
        for obj in cls.all():
            if all(getattr(obj, k, None) == v for k, v in filters.items()):
                return obj
        return None

    @classmethod
    def count(cls, **filters):
        return len(cls.find(**filters)) if filters else len(cls.all())


# ------------------------------------------------------------------
# Users
# ------------------------------------------------------------------
class User(UserMixin, BaseDoc):
    collection = "users"
    fields = (
        "name", "usn", "email", "phone", "department", "designation",
        "cabin", "password_hash", "role", "is_active", "is_approved", "created_at",
    )

    def __init__(self, **kwargs):
        self.name = ""
        self.usn = ""
        self.email = ""
        self.phone = None
        self.department = None
        self.designation = None
        self.cabin = None
        self.password_hash = ""
        self.role = "student"
        self._is_active = True
        self.is_approved = True
        self.created_at = None
        super().__init__(**kwargs)

    @property
    def is_active(self):
        return self._is_active

    @is_active.setter
    def is_active(self, value):
        self._is_active = bool(value)

    def get_id(self):
        return str(self.id)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role == "admin"

    def __repr__(self):
        return f"<User {self.usn}>"


# ------------------------------------------------------------------
# Categories
# ------------------------------------------------------------------
class Category(BaseDoc):
    collection = "categories"
    fields = ("name", "is_sensitive")

    def __init__(self, **kwargs):
        self.name = ""
        self.is_sensitive = False
        super().__init__(**kwargs)

    def item_count(self):
        return Item.count(category_id=self.id)

    def __repr__(self):
        return f"<Category {self.name}>"


# ------------------------------------------------------------------
# Items (lost and found posts)
# ------------------------------------------------------------------
class Item(BaseDoc):
    collection = "items"
    fields = (
        "user_id", "item_type", "title", "description", "category_id",
        "location", "item_date", "image_path", "image_public_id", "status",
        "secret_question", "secret_answer", "handed_over_to_id",
        "text_emb", "clip_text_emb", "img_emb", "is_removed", "created_at",
    )

    def __init__(self, **kwargs):
        self.user_id = None
        self.item_type = "lost"
        self.title = ""
        self.description = ""
        self.category_id = None
        self.location = ""
        self.item_date = None
        self.image_path = None          # Cloudinary HTTPS URL (or local filename fallback)
        self.image_public_id = None     # Cloudinary public_id (used to delete on replace)
        self.status = STATUS_OPEN
        self.secret_question = None
        self.secret_answer = None
        self.handed_over_to_id = None
        self.text_emb = None
        self.clip_text_emb = None
        self.img_emb = None
        self.is_removed = False
        self.created_at = None
        super().__init__(**kwargs)

    @property
    def is_lost(self):
        return self.item_type == "lost"

    @property
    def owner(self):
        return User.get(self.user_id)

    @property
    def category(self):
        return Category.get(self.category_id)

    @property
    def handed_over_to(self):
        return User.get(self.handed_over_to_id)

    @property
    def is_sensitive(self):
        cat = self.category
        return bool(cat and cat.is_sensitive)

    def __repr__(self):
        return f"<Item {self.id} {self.item_type} {self.title!r}>"


# ------------------------------------------------------------------
# AI Matches
# ------------------------------------------------------------------
class Match(BaseDoc):
    collection = "matches"
    fields = (
        "lost_item_id", "found_item_id", "score", "text_score", "image_score",
        "explanation", "hidden_by_lost", "hidden_by_found", "notified", "created_at",
    )

    def __init__(self, **kwargs):
        self.lost_item_id = None
        self.found_item_id = None
        self.score = 0.0
        self.text_score = None
        self.image_score = None
        self.explanation = ""
        self.hidden_by_lost = False
        self.hidden_by_found = False
        self.notified = False
        self.created_at = None
        super().__init__(**kwargs)

    @property
    def lost_item(self):
        return Item.get(self.lost_item_id)

    @property
    def found_item(self):
        return Item.get(self.found_item_id)


# ------------------------------------------------------------------
# Claims
# ------------------------------------------------------------------
class Claim(BaseDoc):
    collection = "claims"
    fields = (
        "found_item_id", "claimant_id", "lost_item_id", "answer", "status",
        "prev_item_status", "otp", "otp_expires_at", "otp_attempts",
        "admin_id", "admin_note", "decided_at", "completed_at", "created_at",
    )

    def __init__(self, **kwargs):
        self.found_item_id = None
        self.claimant_id = None
        self.lost_item_id = None
        self.answer = ""
        self.status = "Pending"
        self.prev_item_status = None
        self.otp = None
        self.otp_expires_at = None
        self.otp_attempts = 0
        self.admin_id = None
        self.admin_note = None
        self.decided_at = None
        self.completed_at = None
        self.created_at = None
        super().__init__(**kwargs)

    @property
    def found_item(self):
        return Item.get(self.found_item_id)

    @property
    def lost_item(self):
        return Item.get(self.lost_item_id)

    @property
    def claimant(self):
        return User.get(self.claimant_id)

    @property
    def admin(self):
        return User.get(self.admin_id)


# ------------------------------------------------------------------
# In-app Messages
# ------------------------------------------------------------------
class Message(BaseDoc):
    collection = "messages"
    fields = ("item_id", "sender_id", "receiver_id", "body", "is_read", "created_at")

    def __init__(self, **kwargs):
        self.item_id = None
        self.sender_id = None
        self.receiver_id = None
        self.body = ""
        self.is_read = False
        self.created_at = None
        super().__init__(**kwargs)

    @property
    def item(self):
        return Item.get(self.item_id)

    @property
    def sender(self):
        return User.get(self.sender_id)

    @property
    def receiver(self):
        return User.get(self.receiver_id)


# ------------------------------------------------------------------
# Notifications
# ------------------------------------------------------------------
class Notification(BaseDoc):
    collection = "notifications"
    fields = ("user_id", "text", "link", "is_read", "created_at")

    def __init__(self, **kwargs):
        self.user_id = None
        self.text = ""
        self.link = None
        self.is_read = False
        self.created_at = None
        super().__init__(**kwargs)
