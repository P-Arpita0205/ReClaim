"""
routes/main.py - Home page, student dashboard and notifications (Firestore-backed).
"""
from datetime import datetime
from flask import Blueprint, render_template, url_for, jsonify
from flask_login import login_required, current_user

from models import Item, Notification, Claim
from config import STATUS_MATCHED, STATUS_RETURNED
from utils import student_required

bp = Blueprint("main", __name__)


@bp.route("/dashboard")
@login_required
@student_required
def dashboard():
    """Student's dedicated dashboard: summary metrics, posts, claims and recent alerts."""
    my_items = [i for i in Item.find(user_id=current_user.id, is_removed=False)]
    my_items.sort(key=lambda i: i.created_at, reverse=True)
    lost_items = [i for i in my_items if i.item_type == "lost"]
    found_items = [i for i in my_items if i.item_type == "found"]
    claims = sorted(Claim.find(claimant_id=current_user.id),
                    key=lambda c: c.created_at, reverse=True)
    approved_claims = [c for c in claims if c.status == "Approved"]
    recent_notes = sorted(Notification.find(user_id=current_user.id),
                          key=lambda n: n.created_at, reverse=True)[:5]
    summary = {
        "lost": len(lost_items),
        "found": len(found_items),
        "matched": sum(1 for i in my_items if i.status == STATUS_MATCHED),
        "returned": sum(1 for i in my_items if i.status == STATUS_RETURNED),
        "claims": len(claims),
        "approved_claims": len(approved_claims),
    }
    return render_template("dashboard.html",
                           lost_items=lost_items,
                           found_items=found_items,
                           claims=claims,
                           approved_claims=approved_claims,
                           recent_notes=recent_notes,
                           summary=summary,
                           today=datetime.now())


@bp.route("/")
def index():
    """Public home page with live Firestore stats."""
    active_items = [i for i in Item.find(is_removed=False)]
    recent = sorted([i for i in active_items if i.status != "Returned"],
                    key=lambda i: i.created_at, reverse=True)[:6]
    stats = {
        "lost": sum(1 for i in active_items if i.item_type == "lost"),
        "found": sum(1 for i in active_items if i.item_type == "found"),
        # Count returned found items so a linked lost+found pair counts as 1 returned item, not 2
        "returned": sum(1 for i in active_items if i.item_type == "found" and i.status == "Returned"),
    }
    return render_template("index.html", recent=recent, stats=stats)


@bp.route("/notifications")
@login_required
def notifications():
    notes = sorted(Notification.find(user_id=current_user.id),
                   key=lambda n: n.created_at, reverse=True)[:50]
    page = render_template("notifications.html", notes=notes)
    for n in notes:
        if not n.is_read:
            n.is_read = True
            n.save()
    return page


@bp.route("/api/notifications/latest")
@login_required
def latest_notifications():
    """JSON feed used by browser push notifications."""
    notes = sorted(Notification.find(user_id=current_user.id, is_read=False),
                   key=lambda n: n.created_at, reverse=True)[:5]
    return jsonify([
        {"id": n.id, "text": n.text, "link": n.link or url_for("main.notifications")}
        for n in notes
    ])
