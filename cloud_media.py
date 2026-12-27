"""
cloud_media.py - Cloudinary image storage helper for ReClaim.

All uploaded photos are first validated and cleaned with Pillow (stripping
EXIF/GPS metadata and resizing to <= 1024px).
- When CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET are
  configured in .env, photos are uploaded to Cloudinary (folder: reclaim/items)
  and fetched securely on the server when serving /image/<item_id> or computing
  CLIP embeddings.
- When Cloudinary keys are not set yet (or in offline tests), photos are saved
  in instance/uploads/ so everything works locally out of the box.
"""
import io
import os
import threading
import urllib.request
import uuid
from collections import OrderedDict

from flask import current_app
from PIL import Image, UnidentifiedImageError

MAX_IMAGE_SIDE = 1024
_IMAGE_CACHE_MAX = 64
_image_cache = OrderedDict()
_image_cache_lock = threading.Lock()


def _cache_get(key):
    with _image_cache_lock:
        data = _image_cache.get(key)
        if data is not None:
            _image_cache.move_to_end(key)
        return data


def _cache_put(key, data):
    if not key or not data:
        return
    with _image_cache_lock:
        _image_cache[key] = data
        _image_cache.move_to_end(key)
        while len(_image_cache) > _IMAGE_CACHE_MAX:
            _image_cache.popitem(last=False)


def _cache_evict(key):
    if not key:
        return
    with _image_cache_lock:
        _image_cache.pop(key, None)


def cloudinary_enabled():
    cfg = current_app.config
    return bool(
        not cfg.get("TESTING")
        and cfg.get("CLOUDINARY_CLOUD_NAME")
        and cfg.get("CLOUDINARY_API_KEY")
        and cfg.get("CLOUDINARY_API_SECRET")
    )


def _configure_cloudinary():
    import cloudinary
    cfg = current_app.config
    cloudinary.config(
        cloud_name=cfg["CLOUDINARY_CLOUD_NAME"],
        api_key=cfg["CLOUDINARY_API_KEY"],
        api_secret=cfg["CLOUDINARY_API_SECRET"],
        secure=True,
    )


def allowed_extension(filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext in current_app.config["ALLOWED_IMAGE_EXTENSIONS"]


def _clean_image_bytes(file_storage):
    """Validate an uploaded image with Pillow and return clean JPEG bytes."""
    if not file_storage or not file_storage.filename:
        raise ValueError("No file selected.")
    if not allowed_extension(file_storage.filename):
        raise ValueError("Only JPG, JPEG, PNG or WEBP images are allowed.")

    try:
        img = Image.open(file_storage.stream)
        img.verify()
        file_storage.stream.seek(0)
        img = Image.open(file_storage.stream)
        if img.format not in ("JPEG", "PNG", "WEBP"):
            raise ValueError("Unsupported image format.")
        img = img.convert("RGB")
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise ValueError("The uploaded file is not a valid image.")

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def upload_image(file_storage):
    """
    Validate and upload an image.
    Returns (image_ref, public_id):
      - Cloudinary mode: (secure_url, cloudinary_public_id)
      - Local fallback : (filename.jpg, None)
    """
    jpeg_bytes = _clean_image_bytes(file_storage)
    return upload_image_bytes(jpeg_bytes)


def upload_image_bytes(jpeg_bytes):
    """Upload already-cleaned JPEG bytes to Cloudinary (or local fallback)."""
    if cloudinary_enabled():
        import cloudinary.uploader
        _configure_cloudinary()
        res = cloudinary.uploader.upload(
            io.BytesIO(jpeg_bytes),
            folder="reclaim/items",
            resource_type="image",
            format="jpg",
        )
        url = res["secure_url"]
        _cache_put(url, jpeg_bytes)
        return url, res["public_id"]

    filename = f"{uuid.uuid4().hex}.jpg"
    os.makedirs(current_app.config["UPLOAD_FOLDER"], exist_ok=True)
    with open(os.path.join(current_app.config["UPLOAD_FOLDER"], filename), "wb") as f:
        f.write(jpeg_bytes)
    _cache_put(filename, jpeg_bytes)
    return filename, None


def delete_stored_image(image_path, public_id=None):
    """Delete an image from Cloudinary or local uploads."""
    _cache_evict(image_path)
    if public_id and cloudinary_enabled():
        import cloudinary.uploader
        _configure_cloudinary()
        try:
            cloudinary.uploader.destroy(public_id, resource_type="image")
        except Exception:
            pass
        return

    if image_path and not image_path.startswith("http"):
        path = os.path.join(current_app.config["UPLOAD_FOLDER"], image_path)
        if os.path.exists(path):
            os.remove(path)


def fetch_image_bytes(image_path):
    """Return raw JPEG bytes for either a Cloudinary HTTPS URL or a local file."""
    if not image_path:
        return None
    cached = _cache_get(image_path)
    if cached is not None:
        return cached
    if image_path.startswith("http://") or image_path.startswith("https://"):
        with urllib.request.urlopen(image_path, timeout=15) as resp:
            data = resp.read()
        _cache_put(image_path, data)
        return data
    path = os.path.join(current_app.config["UPLOAD_FOLDER"], image_path)
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        data = f.read()
    _cache_put(image_path, data)
    return data
