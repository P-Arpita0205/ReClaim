"""
config.py - All settings for ReClaim in one place.

Secret / machine-specific values are read from the .env file.
Firebase Cloud Firestore stores all structured data; Cloudinary stores photos.
"""
import os
import time
from dotenv import load_dotenv

# Use India Standard Time (IST) on cloud hosts (e.g. Render runs in UTC by default)
os.environ.setdefault("TZ", "Asia/Kolkata")
if hasattr(time, "tzset"):
    time.tzset()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _env_bool(name, default="false"):
    """Read a true/false value from the environment."""
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


class Config:
    # ---- Flask core ----
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-me")
    INSTANCE_DIR = os.path.join(BASE_DIR, "instance")

    # ---- Firebase Cloud Firestore ----
    FIREBASE_CREDENTIALS = os.getenv("FIREBASE_CREDENTIALS", "firebase-service-account.json").strip()
    USE_LOCAL_STORE = False   # set True automatically in pytest or when credentials file is absent

    # ---- Cloudinary (Image Storage) ----
    CLOUDINARY_CLOUD_NAME = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    CLOUDINARY_API_KEY = os.getenv("CLOUDINARY_API_KEY", "").strip()
    CLOUDINARY_API_SECRET = os.getenv("CLOUDINARY_API_SECRET", "").strip()

    # Fallback folder used only when Cloudinary keys are not set yet (or in offline tests)
    UPLOAD_FOLDER = os.path.join(INSTANCE_DIR, "uploads")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024          # 5 MB per request
    ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}

    # ---- Registration rules ----
    COLLEGE_EMAIL_DOMAIN = os.getenv("COLLEGE_EMAIL_DOMAIN", "college.edu.in").lower()
    USN_REGEX = os.getenv("USN_REGEX", r"^[1-4][A-Z]{2}\d{2}[A-Z]{2,3}\d{3}$")

    # ---- E-mail ----
    BREVO_API_KEY = os.getenv("BREVO_API_KEY", "").strip()
    MAIL_SERVER = os.getenv("MAIL_SERVER", "").strip()
    MAIL_PORT = int(os.getenv("MAIL_PORT", "587"))
    MAIL_USE_TLS = _env_bool("MAIL_USE_TLS", "true")
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
    MAIL_SENDER = os.getenv("MAIL_SENDER", "ReClaim <no-reply@college.edu.in>")

    # ---- AI matching ----
    ENABLE_AI = _env_bool("ENABLE_AI", "true")
    TEXT_MODEL_NAME = "all-MiniLM-L6-v2"     # English sentence similarity
    CLIP_MODEL_NAME = "clip-ViT-B-32"        # images + image/text cross matching
    MATCH_MIN_SCORE = 40                     # matches below this are not stored
    MATCH_STRONG_SCORE = 75                  # >= this sends an e-mail + marks Matched
    MATCH_TOP_N = 5                          # how many matches to show per item

    # ---- OTP ----
    OTP_VALID_DAYS = 7
    OTP_MAX_ATTEMPTS = 5

    # ---- Pagination ----
    ITEMS_PER_PAGE = 12


# Campus locations shown in the forms (the same-location boost uses these)
CAMPUS_LOCATIONS = [
    "Library", "Main Block", "Canteen", "Auditorium", "Sports Ground",
    "Parking", "Hostel", "CSE Block", "ECE Block", "Mechanical Block",
    "Bus Stop", "Other",
]

# Categories created on first run. True = sensitive (photo hidden publicly)
DEFAULT_CATEGORIES = [
    ("Electronics", False), ("Mobile Phone", False), ("Wallet/Purse", False),
    ("ID Card", True), ("Bank/ATM Card", True), ("Keys", False), ("Bags", False),
    ("Books/Notes", False), ("Water Bottle", False), ("Clothing", False),
    ("Jewellery/Watch", False), ("Calculator", False), ("Other", False),
]

# Item status values (kept as constants to avoid typos)
STATUS_OPEN = "Open"
STATUS_MATCHED = "Matched"
STATUS_CLAIMED = "Claimed"
STATUS_RETURNED = "Returned"
ITEM_STATUSES = [STATUS_OPEN, STATUS_MATCHED, STATUS_CLAIMED, STATUS_RETURNED]
