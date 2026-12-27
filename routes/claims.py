"""
routes/claims.py - Student claim submission and viewing their own handover OTP (Firestore-backed).
"""
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user

from forms import ClaimForm
from models import Item, Claim, User
from config import STATUS_OPEN, STATUS_MATCHED, STATUS_CLAIMED
from utils import student_required, notify

bp = Blueprint("claims", __name__)


@bp.route("/items/<int:item_id>/claim", methods=["GET", "POST"])
@login_required
@student_required
def new(item_id):
    item = Item.get(item_id) or abort(404)
    if item.is_lost or item.is_removed:
        abort(404)
    if item.user_id == current_user.id:
        flash("You cannot claim an item you posted yourself.", "warning")
        return redirect(url_for("items.detail", item_id=item.id))
    if item.status not in (STATUS_OPEN, STATUS_MATCHED):
        flash("This item is already claimed or returned.", "warning")
        return redirect(url_for("items.detail", item_id=item.id))

    active = any(c.status in ("Pending", "Approved") for c in Claim.find(found_item_id=item.id))
    if active:
        flash("Someone already has an active claim on this item.", "warning")
        return redirect(url_for("items.detail", item_id=item.id))

    form = ClaimForm()
    my_lost = [
        i for i in Item.find(user_id=current_user.id, item_type="lost", is_removed=False)
        if i.status in (STATUS_OPEN, STATUS_MATCHED)
    ]
    my_lost.sort(key=lambda i: i.created_at, reverse=True)
    form.lost_item.choices = [(0, "-- None --")] + [(i.id, i.title) for i in my_lost]

    if request.method == "GET":
        pre = request.args.get("lost_id", type=int)
        if pre and any(i.id == pre for i in my_lost):
            form.lost_item.data = pre

    if form.validate_on_submit():
        lost_id = form.lost_item.data if form.lost_item.data else None
        if lost_id and not any(i.id == lost_id for i in my_lost):
            lost_id = None

        Claim(
            found_item_id=item.id,
            claimant_id=current_user.id,
            lost_item_id=lost_id,
            answer=form.answer.data.strip(),
            status="Pending",
            prev_item_status=item.status,
        ).save()
        item.status = STATUS_CLAIMED
        item.save()

        notify(item.user_id,
               f"Someone submitted a claim for your found item \"{item.title}\". "
               "The admin office will verify it.",
               url_for("items.detail", item_id=item.id))
        if item.handed_over_to_id:
            notify(item.handed_over_to_id,
                   f"New claim by {current_user.usn} for \"{item.title}\" (handed over to you).",
                   url_for("admin.claims"))
        else:
            for admin in User.find(role="admin", is_active=True):
                notify(admin.id,
                       f"New claim by {current_user.usn} for \"{item.title}\".",
                       url_for("admin.claims"))

        flash("Claim submitted! The admin office will review your answer.", "success")
        return redirect(url_for("claims.my_claims"))

    return render_template("claims/new.html", item=item, form=form)


@bp.route("/claims")
@login_required
@student_required
def my_claims():
    claims = sorted(Claim.find(claimant_id=current_user.id),
                    key=lambda c: c.created_at, reverse=True)
    return render_template("claims/my_claims.html", claims=claims)
