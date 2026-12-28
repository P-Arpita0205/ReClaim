"""
matching.py - The AI part of ReClaim (CPU-friendly MiniLM + CLIP).

Stores embeddings as compact bytes in each item's Firestore document and
reads photos via cloud_media.fetch_image_bytes (works for both Cloudinary
URLs and local fallback files).
"""
import difflib
import io
import logging
import os
import re
import threading

import numpy as np
from flask import current_app
from PIL import Image

# Avoid HuggingFace Xet download stalls on Windows when downloading models
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

from config import STATUS_OPEN, STATUS_MATCHED, STATUS_RETURNED

log = logging.getLogger(__name__)

WEIGHTS_BOTH_PHOTOS = {"text": 0.45, "image": 0.40, "cross": 0.15}
WEIGHTS_ONE_PHOTO = {"text": 0.70, "cross": 0.30}

TEXT_RANGE = (0.10, 0.80)
IMAGE_RANGE = (0.50, 0.92)
CROSS_RANGE = (0.15, 0.33)

LOCATION_BOOST = 0.05
DATE_BOOST_NEAR = 0.05
DATE_BOOST_WEEK = 0.02
CATEGORY_BOOST = 0.06
CATEGORY_MISMATCH_FACTOR = 0.85
COLOR_MATCH_BOOST = 0.05
COLOR_CONFLICT_PENALTY = 0.12
BRAND_MATCH_BOOST = 0.06

CLIP_MAX_WORDS = 40

_COLORS = {
    "black", "white", "blue", "red", "green", "yellow", "pink", "purple",
    "orange", "brown", "grey", "gray", "silver", "gold", "golden", "beige",
    "maroon", "navy", "teal", "cyan", "violet", "transparent", "clear",
}
_COLOR_ALIASES = {"gray": "grey", "golden": "gold", "navy": "blue", "cyan": "blue", "clear": "transparent"}

_BRANDS = {
    "milton", "cello", "tupperware", "borosil", "hydroflask",
    "dell", "hp", "lenovo", "asus", "acer", "apple", "macbook", "iphone", "ipad", "airpods",
    "samsung", "oneplus", "xiaomi", "redmi", "realme", "vivo", "oppo", "pixel", "motorola", "nokia",
    "sony", "jbl", "boat", "bose", "sennheiser", "skullcandy", "anker",
    "casio", "titan", "fastrack", "fossil", "timex", "sonata", "rolex", "gshock",
    "skybag", "skybags", "wildcraft", "american", "tourister", "safari", "fgear", "nike", "adidas", "puma",
    "parker", "classmate", "camlin", "rayban", "lenskart", "allen", "solly", "woodland",
}

_text_model = None
_clip_model = None
_model_lock = threading.Lock()
_torch_tuned = False

_STOP_WORDS = {
    "a", "an", "the", "is", "are", "was", "were", "in", "on", "at", "to", "of",
    "for", "with", "and", "or", "my", "this", "that", "it", "near", "from",
    "lost", "found", "item", "color", "colour",
}


def _tune_torch_cpu():
    """Limit PyTorch CPU threads to physical-core sweet spot to prevent hyperthread contention."""
    global _torch_tuned
    if _torch_tuned:
        return
    try:
        import torch
        cores = os.cpu_count() or 2
        torch.set_num_threads(max(1, min(4, cores // 2 or cores)))
    except Exception:
        pass
    _torch_tuned = True


def _load_model(name):
    """Load from local cache first (instant offline); download only if missing."""
    _tune_torch_cpu()
    from sentence_transformers import SentenceTransformer
    try:
        return SentenceTransformer(name, device="cpu", local_files_only=True)
    except Exception:
        log.info("Downloading model %s (first run only)...", name)
        return SentenceTransformer(name, device="cpu")


def _get_text_model():
    global _text_model
    if _text_model is None:
        with _model_lock:
            if _text_model is None:
                _text_model = _load_model(current_app.config["TEXT_MODEL_NAME"])
    return _text_model


def _get_clip_model():
    global _clip_model
    if _clip_model is None:
        with _model_lock:
            if _clip_model is None:
                _clip_model = _load_model(current_app.config["CLIP_MODEL_NAME"])
    return _clip_model


def warmup_models(app):
    """Pre-load MiniLM and CLIP in parallel in the background on server startup."""
    from concurrent.futures import ThreadPoolExecutor

    def _run():
        with app.app_context():
            try:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    f1 = pool.submit(_get_text_model)
                    f2 = pool.submit(_get_clip_model)
                    f1.result()
                    f2.result()
                log.info("AI models pre-loaded and ready.")
            except Exception as e:
                log.warning("AI model warmup skipped: %s", e)

    threading.Thread(target=_run, daemon=True).start()


def to_blob(vec):
    return None if vec is None else np.asarray(vec, dtype=np.float32).tobytes()


def from_blob(blob):
    return None if blob is None else np.frombuffer(blob, dtype=np.float32)


def item_text(item):
    cat = item.category.name if item.category else "Item"
    return f"{item.title}. {item.description}. Category: {cat}"


def clip_text(item):
    cat = item.category.name if item.category else "item"
    words = f"a photo of a {cat}: {item.title}. {item.description}".split()
    return " ".join(words[:CLIP_MAX_WORDS])


def _extract_colors(item):
    words = re.findall(r"[a-z]+", f"{item.title} {item.description}".lower())
    return {_COLOR_ALIASES.get(w, w) for w in words if w in _COLORS}


def _extract_brands(item):
    words = re.findall(r"[a-z0-9]+", f"{item.title} {item.description}".lower())
    return {w for w in words if w in _BRANDS}


def compute_embeddings(item, image_bytes=None):
    """Compute normalised MiniLM + CLIP embeddings fast under torch.inference_mode."""
    import torch

    text_model = _get_text_model()
    clip_model = _get_clip_model()

    with torch.inference_mode():
        item.text_emb = to_blob(
            text_model.encode(item_text(item), normalize_embeddings=True, show_progress_bar=False)
        )
        item.clip_text_emb = to_blob(
            clip_model.encode(clip_text(item), normalize_embeddings=True, show_progress_bar=False)
        )

        item.img_emb = None
        if item.image_path:
            from utils import read_image_bytes
            try:
                raw = image_bytes if image_bytes is not None else read_image_bytes(item.image_path)
                if raw:
                    with Image.open(io.BytesIO(raw)) as img:
                        rgb = img.convert("RGB")
                        # Pre-shrink to 256px (CLIP ViT-B/32 uses 224x224) to skip heavy tensor resizing
                        rgb.thumbnail((256, 256), Image.Resampling.BILINEAR)
                        vec = clip_model.encode(rgb, normalize_embeddings=True, show_progress_bar=False)
                    item.img_emb = to_blob(vec)
            except Exception:
                log.warning("Could not read image for item %s", item.id)


def _cos(a, b):
    return float(np.dot(a, b))


def _rescale(value, low_high):
    low, high = low_high
    return max(0.0, min(1.0, (value - low) / (high - low)))


def _describe(value, kind):
    if value >= 0.75:
        word = "very similar"
    elif value >= 0.5:
        word = "similar"
    elif value >= 0.25:
        word = "somewhat similar"
    else:
        word = "not very similar"
    return f"{kind} {word} ({value * 100:.0f}%)"


def score_pair(lost, found):
    T = _rescale(_cos(from_blob(lost.text_emb), from_blob(found.text_emb)), TEXT_RANGE)
    lost_img, found_img = from_blob(lost.img_emb), from_blob(found.img_emb)

    cross_values = []
    if found_img is not None:
        cross_values.append(_cos(from_blob(lost.clip_text_emb), found_img))
    if lost_img is not None:
        cross_values.append(_cos(from_blob(found.clip_text_emb), lost_img))
    X = _rescale(sum(cross_values) / len(cross_values), CROSS_RANGE) if cross_values else None

    I = None
    if lost_img is not None and found_img is not None:
        I = _rescale(_cos(lost_img, found_img), IMAGE_RANGE)

    if I is not None:
        w = WEIGHTS_BOTH_PHOTOS
        base = w["text"] * T + w["image"] * I + w["cross"] * X
    elif X is not None:
        w = WEIGHTS_ONE_PHOTO
        base = w["text"] * T + w["cross"] * X
    else:
        base = T

    reasons = []
    if I is not None:
        reasons.append(_describe(I, "Photos look"))
    elif X is not None:
        reasons.append(_describe(X, "Photo fits the description:"))
    reasons.append(_describe(T, "Descriptions are"))

    # Structured attribute signals: category, colour, brand/model, location, date
    boost = 0.0
    if lost.category_id and found.category_id:
        if lost.category_id == found.category_id:
            boost += CATEGORY_BOOST
            if lost.category:
                reasons.append(f"Same category: {lost.category.name}")
        elif base < 0.78:
            base *= CATEGORY_MISMATCH_FACTOR

    c_lost, c_found = _extract_colors(lost), _extract_colors(found)
    if c_lost and c_found:
        common_c = c_lost & c_found
        if common_c:
            boost += COLOR_MATCH_BOOST
            reasons.append(f"Matching colour: {', '.join(sorted(common_c))}")
        else:
            boost -= COLOR_CONFLICT_PENALTY
            reasons.append("Different colours mentioned")

    b_lost, b_found = _extract_brands(lost), _extract_brands(found)
    if b_lost and b_found and (b_lost & b_found):
        boost += BRAND_MATCH_BOOST
        reasons.append(f"Same brand: {', '.join(sorted(b_lost & b_found)).title()}")

    if lost.location == found.location:
        boost += LOCATION_BOOST
        reasons.append(f"Same location: {lost.location}")

    day_diff = (found.item_date - lost.item_date).days
    gap = abs(day_diff)
    if -1 <= day_diff <= 3:
        boost += DATE_BOOST_NEAR
    elif -2 <= day_diff <= 7:
        boost += DATE_BOOST_WEEK
    reasons.append("Same day" if gap == 0 else f"Dates {gap} day{'s' if gap > 1 else ''} apart")

    final = max(0.0, min(1.0, base + boost)) * 100
    return {
        "score": round(final, 1),
        "text_score": round(T * 100, 1),
        "image_score": round(I * 100, 1) if I is not None else None,
        "explanation": " · ".join(reasons),
    }


def _tokens(text):
    words = re.findall(r"[a-z0-9]{2,}", (text or "").lower())
    return {w for w in words if w not in _STOP_WORDS}


def fast_score_pair(lost, found):
    """
    Ultra-fast (<1 ms, zero extra RAM) lexical + metadata matcher.
    Gives instant match results immediately on submit (and works on Render Free Tier
    even when heavy CLIP/MiniLM models are disabled).
    """
    t1, t2 = (lost.title or "").lower().strip(), (found.title or "").lower().strip()
    title_sim = difflib.SequenceMatcher(None, t1, t2).ratio() if (t1 and t2) else 0.0

    w1 = _tokens(f"{lost.title} {lost.description}")
    w2 = _tokens(f"{found.title} {found.description}")
    if w1 and w2:
        overlap = len(w1 & w2)
        token_sim = (2.0 * overlap) / (len(w1) + len(w2))
    else:
        token_sim = 0.0

    # Weight title/keyword match heavily so matching item names score high
    text_sim = max(title_sim, token_sim) * 0.72 + min(title_sim, token_sim) * 0.28
    same_cat = lost.category_id == found.category_id
    if same_cat:
        base = min(1.0, text_sim + 0.16)
    else:
        base = text_sim * 0.75

    reasons = [_describe(text_sim, "Title & description are")]
    if same_cat and lost.category:
        reasons.append(f"Same category: {lost.category.name}")

    boost = 0.0
    if lost.location == found.location:
        boost += LOCATION_BOOST
        reasons.append(f"Same location: {lost.location}")
    gap = abs((found.item_date - lost.item_date).days)
    if gap <= 3:
        boost += DATE_BOOST_NEAR
    elif gap <= 7:
        boost += DATE_BOOST_WEEK
    reasons.append("Same day" if gap == 0 else f"Dates {gap} day{'s' if gap > 1 else ''} apart")

    # Colour & brand signals in fast matcher too
    c_lost, c_found = _extract_colors(lost), _extract_colors(found)
    if c_lost and c_found:
        if c_lost & c_found:
            boost += COLOR_MATCH_BOOST
            reasons.append(f"Matching colour: {', '.join(sorted(c_lost & c_found))}")
        else:
            boost -= COLOR_CONFLICT_PENALTY
            reasons.append("Different colours mentioned")

    b_lost, b_found = _extract_brands(lost), _extract_brands(found)
    if b_lost and b_found and (b_lost & b_found):
        boost += BRAND_MATCH_BOOST
        reasons.append(f"Same brand: {', '.join(sorted(b_lost & b_found)).title()}")

    # Require at least some textual overlap so same-category unrelated items don't match
    if text_sim < 0.18:
        final = text_sim * 100
    else:
        final = max(0.0, min(1.0, base + boost)) * 100

    return {
        "score": round(final, 1),
        "text_score": round(text_sim * 100, 1),
        "image_score": None,
        "explanation": " · ".join(reasons),
    }


def fast_match_item(item, base_url=""):
    """Run instant lexical + metadata matching synchronously (<5 ms)."""
    from models import Item, Match

    other_type = "found" if item.is_lost else "lost"
    others = [
        it for it in Item.find(item_type=other_type, is_removed=False)
        if it.status != STATUS_RETURNED and it.user_id != item.user_id
    ]
    min_score = current_app.config["MATCH_MIN_SCORE"]
    strong_score = current_app.config["MATCH_STRONG_SCORE"]

    for other in others:
        lost, found = (item, other) if item.is_lost else (other, item)
        result = fast_score_pair(lost, found)
        match = Match.find_one(lost_item_id=lost.id, found_item_id=found.id)

        if result["score"] < min_score:
            if match and not (match.hidden_by_lost or match.hidden_by_found):
                match.delete()
            continue

        if match is None:
            match = Match(lost_item_id=lost.id, found_item_id=found.id)
        match.score = result["score"]
        match.text_score = result["text_score"]
        match.image_score = result["image_score"]
        match.explanation = result["explanation"]
        match.save()

        if match.score >= strong_score:
            _handle_strong_match(match, base_url=base_url)

    refresh_status(item)
    return len(top_matches_for(item, item.owner))


def _candidates(item):
    from models import Item
    other_type = "found" if item.is_lost else "lost"
    return [
        it for it in Item.find(item_type=other_type, is_removed=False)
        if it.status != STATUS_RETURNED and it.user_id != item.user_id and it.text_emb is not None
    ]


def process_item(item, image_bytes=None, base_url=""):
    if not current_app.config.get("ENABLE_AI", True):
        return 0
    from models import Match

    compute_embeddings(item, image_bytes=image_bytes)
    item.save()

    min_score = current_app.config["MATCH_MIN_SCORE"]
    strong_score = current_app.config["MATCH_STRONG_SCORE"]

    for other in _candidates(item):
        lost, found = (item, other) if item.is_lost else (other, item)
        result = score_pair(lost, found)
        match = Match.find_one(lost_item_id=lost.id, found_item_id=found.id)

        if result["score"] < min_score:
            if match and not (match.hidden_by_lost or match.hidden_by_found):
                match.delete()
            continue

        if match is None:
            match = Match(lost_item_id=lost.id, found_item_id=found.id)
        match.score = result["score"]
        match.text_score = result["text_score"]
        match.image_score = result["image_score"]
        match.explanation = result["explanation"]
        match.save()

        if match.score >= strong_score:
            _handle_strong_match(match, base_url=base_url)

    refresh_status(item)
    return len(top_matches_for(item, item.owner))


def process_item_async(item, image_bytes=None, base_url=""):
    """
    Give instant match results synchronously (<5 ms via fast_match_item), then
    optionally refine with full MiniLM + CLIP embeddings in a background thread.
    Returns (instant_match_count, ai_bg_started).
    """
    if current_app.config.get("TESTING"):
        if current_app.config.get("ENABLE_AI", True):
            return process_item(item, image_bytes=image_bytes, base_url=base_url), False
        return 0, False

    # Step 1: Instant matches right now (<5 ms) so user sees matches immediately
    instant_count = fast_match_item(item, base_url=base_url)

    if not current_app.config.get("ENABLE_AI", True):
        return instant_count, False

    # Step 2: Refine with full MiniLM + CLIP in background
    app = current_app._get_current_object()
    item_id = item.id

    def _run():
        with app.app_context():
            try:
                from models import Item
                fresh = Item.get(item_id)
                if fresh and not fresh.is_removed:
                    process_item(fresh, image_bytes=image_bytes, base_url=base_url)
            except Exception as e:
                log.warning("Background AI matching failed for item %s: %s", item_id, e)

    threading.Thread(target=_run, daemon=True).start()
    return instant_count, True


def _handle_strong_match(match, base_url=""):
    from utils import notify
    from emailer import send_email

    lost, found = match.lost_item, match.found_item
    for it in (lost, found):
        if it and it.status == STATUS_OPEN:
            it.status = STATUS_MATCHED
            it.save()

    if match.notified:
        return
    match.notified = True
    match.save()

    pairs = [
        (lost.owner, lost, f"Good news! A found item \"{found.title}\" looks like your lost "
                           f"\"{lost.title}\" ({match.score:.0f}% match)."),
        (found.owner, found, f"Your found item \"{found.title}\" may belong to someone who lost "
                             f"\"{lost.title}\" ({match.score:.0f}% match)."),
    ]
    for user, own_item, text in pairs:
        link = f"/items/{own_item.id}"
        full_link = f"{base_url.rstrip('/')}{link}" if base_url else link
        notify(user.id, text, link)
        send_email(
            to=user.email,
            subject="ReClaim: strong match found for your item",
            body=(f"Hi {user.name},\n\n{text}\n\nWhy we think so: {match.explanation}\n\n"
                  f"Open ReClaim to view the match: {full_link}\n\n"
                  "Lost it? ReClaim it.\n- ReClaim team"),
        )


def refresh_status(item):
    if item.status not in (STATUS_OPEN, STATUS_MATCHED):
        return
    strong = current_app.config["MATCH_STRONG_SCORE"]
    has_strong = any(m.score >= strong for m, _ in top_matches_for(item, item.owner))
    item.status = STATUS_MATCHED if has_strong else STATUS_OPEN
    item.save()


def top_matches_for(item, user):
    from models import Match
    if item.is_lost:
        rows = Match.find(lost_item_id=item.id, hidden_by_lost=False)
    else:
        rows = Match.find(found_item_id=item.id, hidden_by_found=False)

    valid = []
    for m in rows:
        other = m.found_item if item.is_lost else m.lost_item
        if other and not other.is_removed and other.status != STATUS_RETURNED:
            valid.append((m, other))
    valid.sort(key=lambda pair: pair[0].score, reverse=True)
    return valid[:current_app.config["MATCH_TOP_N"]]
