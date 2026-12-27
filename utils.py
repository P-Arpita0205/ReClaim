"""
utils.py - Shared helper functions (roles, Cloudinary image helpers, OTP, notifications).
"""
import secrets
from functools import wraps

from flask import abort
from flask_login import current_user

from cloud_media import upload_image, delete_stored_image, fetch_image_bytes


# ------------------------------------------------------------------
# Role checks (enforced on the SERVER)
# ------------------------------------------------------------------
def admin_required(view):
    """Use below @login_required. Returns 403 for non-admins."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapper


def student_required(view):
    """Only students can post items / claim (admins manage, they don't post)."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapper


# ------------------------------------------------------------------
# Image helpers (delegated to Cloudinary via cloud_media.py)
# ------------------------------------------------------------------
def save_image(file_storage):
    """Validate and upload an image to Cloudinary (or local fallback). Returns (url_or_name, public_id)."""
    return upload_image(file_storage)


def delete_image(image_path, public_id=None):
    delete_stored_image(image_path, public_id)


def read_image_bytes(image_path):
    return fetch_image_bytes(image_path)


# ------------------------------------------------------------------
# Notifications + OTP
# ------------------------------------------------------------------
def notify(user_id, text, link=None):
    """Save an in-app notification in Firestore."""
    from models import Notification
    Notification(user_id=user_id, text=text, link=link).save()


def generate_otp():
    """Cryptographically secure 6-digit code, e.g. '048213'."""
    return f"{secrets.randbelow(1_000_000):06d}"
