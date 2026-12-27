"""
routes/matches.py - Actions on AI matches and the "I found this" alert (Firestore-backed).
"""
from flask import Blueprint, redirect, url_for, flash, abort, current_app
from flask_login import login_required, current_user

from forms import EmptyForm, FoundThisForm
from models import Item, Match, Message
from config import STATUS_RETURNED
from utils import student_required, notify
from emailer import send_email
import matching

bp = Blueprint("matches", __name__)


@bp.route("/matches/<int:match_id>/hide", methods=["POST"])
@login_required
@student_required
def hide(match_id):
    match = Match.get(match_id) or abort(404)

    if current_user.id == match.lost_item.user_id:
        own_item = match.lost_item
        side = "lost"
    elif current_user.id == match.found_item.user_id:
        own_item = match.found_item
        side = "found"
    else:
        abort(403)

    if EmptyForm().validate_on_submit():
        if side == "lost":
            match.hidden_by_lost = True
        else:
            match.hidden_by_found = True
        match.save()
        matching.refresh_status(own_item)
        flash("Match hidden.", "info")

    return redirect(url_for("items.detail", item_id=own_item.id))


@bp.route("/items/<int:item_id>/found-this", methods=["POST"])
@login_required
@student_required
def found_this(item_id):
    item = Item.get(item_id) or abort(404)
    if not item.is_lost or item.is_removed or item.status == STATUS_RETURNED:
        abort(400)
    if item.user_id == current_user.id:
        abort(403)

    form = FoundThisForm()
    if form.validate_on_submit():
        body = form.body.data.strip()

        Message(
            item_id=item.id,
            sender_id=current_user.id,
            receiver_id=item.user_id,
            body=f"[I found this] {body}",
        ).save()

        link = (url_for("messages.thread", item_id=item.id, other_id=current_user.id)
                if "messages.thread" in current_app.view_functions
                else url_for("items.detail", item_id=item.id))
        notify(item.user_id,
               f"{current_user.name.split()[0]} says they found your \"{item.title}\".",
               link)

        send_email(
            to=item.owner.email,
            subject=f"ReClaim: someone may have found your {item.title}",
            body=(f"Hi {item.owner.name},\n\n"
                  f"{current_user.name.split()[0]} clicked 'I found this' on your lost item "
                  f"\"{item.title}\" and sent a message:\n\n"
                  f"\"{body}\"\n\n"
                  f"Log in to ReClaim to reply in-app: {url_for('items.detail', item_id=item.id, _external=True)}\n\n"
                  "Lost it? ReClaim it.\n- ReClaim team"),
        )
        flash("Owner alerted! You can continue chatting in Messages.", "success")
    else:
        for errs in form.errors.values():
            for e in errs:
                flash(e, "danger")

    return redirect(url_for("items.detail", item_id=item.id))
