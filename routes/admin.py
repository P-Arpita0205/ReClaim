"""
routes/admin.py - Faculty / office staff admin panel (Firestore-backed).
"""
import secrets
from datetime import datetime, timedelta

from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, current_app
from flask_login import login_required, current_user

from forms import DecisionForm, OTPForm, CategoryForm, EmptyForm
from models import User, Category, Item, Claim
from config import STATUS_OPEN, STATUS_RETURNED
from utils import admin_required, notify, generate_otp
from emailer import send_email
import matching

bp = Blueprint("admin", __name__, url_prefix="/admin")


def _can_manage_claim(claim):
    if current_user.designation == "Faculty":
        fi = claim.found_item
        return fi is not None and fi.handed_over_to_id == current_user.id
    return True


def _can_approve_student(student):
    if current_user.designation == "Faculty":
        return student.department == current_user.department
    return True


def _dashboard_data():
    """Collect REAL stats, chart series and activity feed from Firestore (scoped for faculty admins)."""
    is_faculty = current_user.designation == "Faculty"
    now_dt = datetime.now()
    week_ago = now_dt - timedelta(days=7)

    all_claims = Claim.all()
    if is_faculty:
        all_claims = [c for c in all_claims if c.found_item and c.found_item.handed_over_to_id == current_user.id]

    students = User.find(role="student")
    if is_faculty:
        students = [u for u in students if u.department == current_user.department]
    pending_u = [u for u in students if not u.is_approved]
    approved_students = [u for u in students if u.is_approved]

    live_items = Item.find(is_removed=False)
    open_items = [i for i in live_items if i.status != STATUS_RETURNED]

    def _when(d):
        return d or datetime.min

    stats = {
        "pending_claims": sum(1 for c in all_claims if c.status == "Pending"),
        "approved_claims": sum(1 for c in all_claims if c.status == "Approved"),
        "pending_signups": len(pending_u),
        "active_items": len(open_items),
        # A linked lost+found pair counts as ONE returned item
        "returned_items": sum(1 for i in live_items if i.item_type == "found" and i.status == STATUS_RETURNED),
        "students": len(approved_students),
        "categories": Category.count(),
        # Real weekly movement (only shown when > 0)
        "new_items_week": sum(1 for i in live_items if _when(i.created_at) >= week_ago),
        "new_students_week": sum(1 for u in approved_students if _when(u.created_at) >= week_ago),
        "returned_week": sum(1 for c in all_claims if c.status == "Completed"
                             and _when(c.completed_at or c.decided_at) >= week_ago),
    }

    # ---- Chart A: Lost vs Found ----
    lost_n = sum(1 for i in live_items if i.item_type == "lost")
    found_n = sum(1 for i in live_items if i.item_type == "found")

    # ---- Chart B: Claims overview ----
    claim_counts = {s: sum(1 for c in all_claims if c.status == s)
                    for s in ("Pending", "Approved", "Completed", "Rejected")}

    # ---- Chart C: Platform activity, last 14 days ----
    days = [(now_dt - timedelta(days=n)).date() for n in range(13, -1, -1)]
    index = {d: k for k, d in enumerate(days)}
    series = {"reports": [0] * 14, "claims": [0] * 14, "signups": [0] * 14}
    for i in live_items:
        if i.created_at and i.created_at.date() in index:
            series["reports"][index[i.created_at.date()]] += 1
    for c in all_claims:
        if c.created_at and c.created_at.date() in index:
            series["claims"][index[c.created_at.date()]] += 1
    for u in students:
        if u.created_at and u.created_at.date() in index:
            series["signups"][index[u.created_at.date()]] += 1
    active_days = sum(1 for k in range(14) if series["reports"][k] + series["claims"][k] + series["signups"][k] > 0)

    charts = {
        "lostFound": {"labels": ["Lost", "Found"], "data": [lost_n, found_n], "total": lost_n + found_n},
        "claims": {"labels": ["Pending", "Approved", "Completed", "Rejected"],
                   "data": [claim_counts["Pending"], claim_counts["Approved"],
                            claim_counts["Completed"], claim_counts["Rejected"]],
                   "total": sum(claim_counts.values())},
        "activity": {"labels": [d.strftime("%d %b") for d in days], "series": series,
                     "total": sum(sum(v) for v in series.values()), "active_days": active_days},
    }

    # ---- Recent activity timeline ----
    events = []
    for u in students:
        events.append({"kind": "signup", "icon": "bi-person-plus", "at": u.created_at,
                       "text": f"{u.name} registered ({u.department or 'N/A'})",
                       "status": "Approved" if u.is_approved else "Pending approval",
                       "tone": "teal" if u.is_approved else "amber"})
    for i in live_items:
        owner = i.owner
        who = owner.name.split()[0] if owner else "Someone"
        events.append({"kind": i.item_type, "at": i.created_at,
                       "icon": "bi-question-circle" if i.item_type == "lost" else "bi-box-seam",
                       "text": f"{who} reported {'a lost' if i.item_type == 'lost' else 'a found'} item: {i.title}",
                       "status": i.status,
                       "tone": "teal" if i.status == STATUS_RETURNED else "amber" if i.status in ("Matched", "Claimed") else "slate"})
    for c in all_claims:
        fi = c.found_item
        cl = c.claimant
        if not fi or not cl:
            continue
        events.append({"kind": "claim", "icon": "bi-clipboard-check", "at": c.created_at,
                       "text": f"{cl.name.split()[0]} submitted a claim for {fi.title}",
                       "status": c.status, "tone": "amber" if c.status in ("Pending", "Approved") else "slate"})
        if c.status == "Completed":
            events.append({"kind": "handover", "icon": "bi-patch-check", "at": c.completed_at or c.decided_at,
                           "text": f"{fi.title} was handed over to {cl.name.split()[0]}",
                           "status": "Returned", "tone": "teal"})
    events = [e for e in events if e["at"]]
    events.sort(key=lambda e: e["at"], reverse=True)

    attention = {
        "signups": stats["pending_signups"],
        "claims": stats["pending_claims"],
        "handovers": stats["approved_claims"],
        "posts": stats["active_items"],
    }
    return stats, charts, events[:8], attention


@bp.route("/")
@login_required
@admin_required
def dashboard():
    stats, charts, activity, attention = _dashboard_data()
    return render_template("admin/dashboard.html", stats=stats, charts=charts,
                           activity=activity, attention=attention,
                           today=datetime.now())


@bp.route("/claims")
@login_required
@admin_required
def claims():
    tab = request.args.get("status", "Pending")
    if tab not in ("Pending", "Approved", "Completed", "Rejected"):
        tab = "Pending"
    rows = Claim.find(status=tab)
    if current_user.designation == "Faculty":
        rows = [c for c in rows if c.found_item and c.found_item.handed_over_to_id == current_user.id]
    rows.sort(key=lambda c: c.created_at, reverse=True)

    # Flag repeat attempts so faculty admins immediately spot a claimant who failed before
    all_rejected = Claim.find(status="Rejected")
    prior_rejected = {}
    for c in rows:
        prev = [
            r for r in all_rejected
            if r.id != c.id and r.found_item_id == c.found_item_id
            and r.claimant_id == c.claimant_id and r.created_at <= c.created_at
        ]
        if prev:
            prev.sort(key=lambda r: r.created_at)
            prior_rejected[c.id] = prev

    return render_template("admin/claims.html", claims=rows, tab=tab,
                           prior_rejected=prior_rejected,
                           decision_form=DecisionForm(), otp_form=OTPForm(),
                           empty_form=EmptyForm())


@bp.route("/claims/<int:claim_id>/approve", methods=["POST"])
@login_required
@admin_required
def approve_claim(claim_id):
    claim = Claim.get(claim_id) or abort(404)
    if not _can_manage_claim(claim):
        abort(403)
    if claim.status != "Pending":
        flash("This claim has already been processed.", "warning")
        return redirect(url_for("admin.claims"))

    form = DecisionForm()
    if form.validate_on_submit():
        claim.status = "Approved"
        claim.admin_id = current_user.id
        claim.admin_note = (form.admin_note.data or "").strip() or None
        claim.decided_at = datetime.now()
        claim.otp = generate_otp()
        claim.otp_expires_at = datetime.now() + timedelta(days=current_app.config["OTP_VALID_DAYS"])
        claim.otp_attempts = 0
        claim.save()

        notify(claim.claimant_id,
               f"Your claim for \"{claim.found_item.title}\" was APPROVED! Open My Claims to view your handover OTP.",
               url_for("claims.my_claims"))

        faculty = claim.found_item.handed_over_to
        cabin_line = (
            f"Collect from: {faculty.name} ({faculty.department} Dept, {faculty.cabin})\n"
            if faculty and faculty.cabin else ""
        )
        send_email(
            to=claim.claimant.email,
            subject=f"ReClaim: Claim Approved — Your Handover OTP ({claim.otp})",
            body=(f"Hi {claim.claimant.name},\n\n"
                  f"Your claim for \"{claim.found_item.title}\" has been approved!\n\n"
                  f"Your 6-digit Handover OTP: {claim.otp}\n"
                  f"Valid until: {claim.otp_expires_at.strftime('%d %b %Y, %I:%M %p')}\n"
                  f"{cabin_line}\n"
                  f"Please keep this OTP private and share it only with the faculty admin at handover.\n\n"
                  "Lost it? ReClaim it.\n- ReClaim team"),
        )
        flash("Claim approved and handover OTP generated for the claimant.", "success")
    return redirect(url_for("admin.claims", status="Approved"))


@bp.route("/claims/<int:claim_id>/reject", methods=["POST"])
@login_required
@admin_required
def reject_claim(claim_id):
    claim = Claim.get(claim_id) or abort(404)
    if not _can_manage_claim(claim):
        abort(403)
    if claim.status != "Pending":
        flash("This claim has already been processed.", "warning")
        return redirect(url_for("admin.claims"))

    form = DecisionForm()
    if form.validate_on_submit():
        claim.status = "Rejected"
        claim.admin_id = current_user.id
        claim.admin_note = (form.admin_note.data or "").strip() or None
        claim.decided_at = datetime.now()
        claim.save()

        item = claim.found_item
        item.status = claim.prev_item_status or STATUS_OPEN
        item.save()
        matching.refresh_status(item)

        notify(claim.claimant_id,
               f"Your claim for \"{item.title}\" was not approved.",
               url_for("claims.my_claims"))
        flash("Claim rejected and item returned to its earlier status.", "info")
    return redirect(url_for("admin.claims", status="Pending"))


@bp.route("/claims/<int:claim_id>/handover", methods=["POST"])
@login_required
@admin_required
def handover(claim_id):
    claim = Claim.get(claim_id) or abort(404)
    if not _can_manage_claim(claim):
        abort(403)
    if claim.status != "Approved":
        flash("This claim is not awaiting handover.", "warning")
        return redirect(url_for("admin.claims", status="Approved"))

    max_tries = current_app.config["OTP_MAX_ATTEMPTS"]
    if claim.otp_attempts >= max_tries:
        flash("OTP is locked due to too many wrong attempts. Click 'Regenerate OTP' first.", "danger")
        return redirect(url_for("admin.claims", status="Approved"))
    if not claim.otp or (claim.otp_expires_at and datetime.now() > claim.otp_expires_at):
        flash("OTP has expired. Click 'Regenerate OTP' to issue a new one.", "danger")
        return redirect(url_for("admin.claims", status="Approved"))

    form = OTPForm()
    if not form.validate_on_submit():
        flash("Please enter a valid 6-digit OTP.", "danger")
        return redirect(url_for("admin.claims", status="Approved"))

    if secrets.compare_digest(form.otp.data.strip(), claim.otp):
        claim.status = "Completed"
        claim.otp = None
        claim.completed_at = datetime.now()
        claim.save()

        fi = claim.found_item
        fi.status = STATUS_RETURNED
        fi.save()
        if claim.lost_item_id:
            li = claim.lost_item
            if li and not li.is_removed:
                li.status = STATUS_RETURNED
                li.save()

        notify(claim.claimant_id,
               f"Handover complete! \"{fi.title}\" is marked Returned.",
               url_for("claims.my_claims"))
        notify(fi.user_id,
               f"Thanks! The item you found (\"{fi.title}\") has been returned to its owner.",
               url_for("items.detail", item_id=fi.id))
        flash("OTP verified! Item marked as Returned.", "success")
        return redirect(url_for("admin.claims", status="Completed"))

    claim.otp_attempts += 1
    claim.save()
    left = max_tries - claim.otp_attempts
    if left <= 0:
        flash("Wrong OTP. OTP is now locked after too many attempts — regenerate a new one.", "danger")
    else:
        flash(f"Wrong OTP. {left} attempt(s) remaining.", "danger")
    return redirect(url_for("admin.claims", status="Approved"))


@bp.route("/claims/<int:claim_id>/regenerate-otp", methods=["POST"])
@login_required
@admin_required
def regenerate_otp(claim_id):
    claim = Claim.get(claim_id) or abort(404)
    if not _can_manage_claim(claim):
        abort(403)
    if claim.status != "Approved":
        abort(400)
    if EmptyForm().validate_on_submit():
        claim.otp = generate_otp()
        claim.otp_expires_at = datetime.now() + timedelta(days=current_app.config["OTP_VALID_DAYS"])
        claim.otp_attempts = 0
        claim.save()
        notify(claim.claimant_id,
               f"A new handover OTP has been generated for \"{claim.found_item.title}\".",
               url_for("claims.my_claims"))
        faculty = claim.found_item.handed_over_to
        cabin_line = (
            f"Collect from: {faculty.name} ({faculty.department} Dept, {faculty.cabin})\n"
            if faculty and faculty.cabin else ""
        )
        send_email(
            to=claim.claimant.email,
            subject=f"ReClaim: New Handover OTP ({claim.otp})",
            body=(f"Hi {claim.claimant.name},\n\n"
                  f"A new handover OTP has been generated for \"{claim.found_item.title}\".\n\n"
                  f"Your new 6-digit Handover OTP: {claim.otp}\n"
                  f"Valid until: {claim.otp_expires_at.strftime('%d %b %Y, %I:%M %p')}\n"
                  f"{cabin_line}\n"
                  f"Please keep this OTP private and share it only with the faculty admin at handover.\n\n"
                  "Lost it? ReClaim it.\n- ReClaim team"),
        )
        flash("New OTP generated and sent to the claimant's account and e-mail.", "success")
    return redirect(url_for("admin.claims", status="Approved"))


@bp.route("/items")
@login_required
@admin_required
def items():
    show_removed = request.args.get("removed") == "1"
    rows = sorted(Item.find(is_removed=show_removed), key=lambda i: i.created_at, reverse=True)
    return render_template("admin/items.html", items=rows, show_removed=show_removed,
                           empty_form=EmptyForm())


@bp.route("/items/<int:item_id>/remove", methods=["POST"])
@login_required
@admin_required
def remove_item(item_id):
    item = Item.get(item_id) or abort(404)
    if EmptyForm().validate_on_submit():
        item.is_removed = True
        item.save()
        notify(item.user_id, f"Your post \"{item.title}\" was removed by an admin.")
        flash(f"Removed post \"{item.title}\".", "info")
    return redirect(url_for("admin.items"))


@bp.route("/items/<int:item_id>/restore", methods=["POST"])
@login_required
@admin_required
def restore_item(item_id):
    item = Item.get(item_id) or abort(404)
    if EmptyForm().validate_on_submit():
        item.is_removed = False
        item.save()
        flash(f"Restored post \"{item.title}\".", "success")
    return redirect(url_for("admin.items", removed="1"))


@bp.route("/users")
@login_required
@admin_required
def users():
    pending_users = User.find(role="student", is_approved=False)
    rows = User.find(is_approved=True)
    if current_user.designation == "Faculty":
        pending_users = [u for u in pending_users if u.department == current_user.department]
        rows = [u for u in rows if u.role == "student" and u.department == current_user.department]
    pending_users.sort(key=lambda u: u.created_at, reverse=True)
    rows.sort(key=lambda u: u.created_at, reverse=True)
    return render_template("admin/users.html", users=rows, pending_users=pending_users,
                           empty_form=EmptyForm())


@bp.route("/users/<int:user_id>/approve", methods=["POST"])
@login_required
@admin_required
def approve_user(user_id):
    user = User.get(user_id) or abort(404)
    if user.role != "student" or user.is_approved:
        flash("This account is already approved.", "info")
        return redirect(url_for("admin.users"))
    if not _can_approve_student(user):
        abort(403)
    if EmptyForm().validate_on_submit():
        user.is_approved = True
        user.save()
        notify(user.id, "Your ReClaim student account has been approved! Welcome.")
        send_email(
            to=user.email,
            subject="ReClaim: your student account is approved",
            body=(f"Hi {user.name},\n\n"
                  f"Your ReClaim registration ({user.usn}) has been approved by {current_user.name}.\n"
                  f"You can now log in and report or claim lost & found items.\n\n"
                  "Lost it? ReClaim it.\n- ReClaim team"),
        )
        flash(f"Approved registration for {user.name} ({user.usn}).", "success")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/reject", methods=["POST"])
@login_required
@admin_required
def reject_user(user_id):
    user = User.get(user_id) or abort(404)
    if user.role != "student" or user.is_approved:
        abort(400)
    if not _can_approve_student(user):
        abort(403)
    if EmptyForm().validate_on_submit():
        email, name = user.email, user.name
        user.delete()
        send_email(
            to=email,
            subject="ReClaim: registration not approved",
            body=(f"Hi {name},\n\n"
                  f"Your ReClaim registration was not approved by your department faculty admin. "
                  f"Please contact your department if you believe this is a mistake.\n\n- ReClaim team"),
        )
        flash(f"Rejected registration for {name}.", "info")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/toggle", methods=["POST"])
@login_required
@admin_required
def toggle_user(user_id):
    user = User.get(user_id) or abort(404)
    if user.id == current_user.id:
        flash("You cannot block your own admin account.", "warning")
        return redirect(url_for("admin.users"))
    if current_user.designation == "Faculty" and (user.role != "student" or user.department != current_user.department):
        abort(403)
    if EmptyForm().validate_on_submit():
        user.is_active = not user.is_active
        user.save()
        state = "unblocked" if user.is_active else "blocked"
        flash(f"{user.name} ({user.usn}) has been {state}.", "info")
    return redirect(url_for("admin.users"))


@bp.route("/categories", methods=["GET", "POST"])
@login_required
@admin_required
def categories():
    form = CategoryForm()
    if form.validate_on_submit():
        name = form.name.data.strip()
        if any(c.name.lower() == name.lower() for c in Category.all()):
            flash("That category already exists.", "warning")
        else:
            Category(name=name, is_sensitive=form.is_sensitive.data).save()
            flash(f"Added category \"{name}\".", "success")
            return redirect(url_for("admin.categories"))
    rows = sorted(Category.all(), key=lambda c: c.name.lower())
    return render_template("admin/categories.html", categories=rows, form=form,
                           empty_form=EmptyForm())


@bp.route("/categories/<int:cat_id>/toggle-sensitive", methods=["POST"])
@login_required
@admin_required
def toggle_sensitive(cat_id):
    cat = Category.get(cat_id) or abort(404)
    if EmptyForm().validate_on_submit():
        cat.is_sensitive = not cat.is_sensitive
        cat.save()
        flash(f"Updated privacy setting for \"{cat.name}\".", "info")
    return redirect(url_for("admin.categories"))


@bp.route("/categories/<int:cat_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_category(cat_id):
    cat = Category.get(cat_id) or abort(404)
    if EmptyForm().validate_on_submit():
        if cat.item_count() > 0:
            flash(f"Cannot delete \"{cat.name}\" because items are using it.", "warning")
        else:
            cat.delete()
            flash(f"Deleted category \"{cat.name}\".", "info")
    return redirect(url_for("admin.categories"))
