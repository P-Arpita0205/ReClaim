"""
routes/messages.py - In-app messaging between owner and finder (Firestore-backed).
"""
from flask import Blueprint, render_template, redirect, url_for, abort
from flask_login import login_required, current_user

from forms import MessageForm
from models import Item, User, Message
from utils import notify

bp = Blueprint("messages", __name__)


def _user_threads(user_id):
    msgs = [m for m in Message.all() if m.sender_id == user_id or m.receiver_id == user_id]
    msgs.sort(key=lambda m: m.created_at, reverse=True)

    threads = []
    seen = set()
    for m in msgs:
        other_id = m.receiver_id if m.sender_id == user_id else m.sender_id
        key = (m.item_id, other_id)
        if key in seen:
            continue
        seen.add(key)
        unread = sum(
            1 for x in msgs
            if x.item_id == m.item_id and x.sender_id == other_id and x.receiver_id == user_id and not x.is_read
        )
        threads.append({
            "item": m.item,
            "other": User.get(other_id),
            "last": m,
            "unread": unread,
        })
    return threads


@bp.route("/messages")
@login_required
def inbox():
    return render_template("messages/inbox.html", threads=_user_threads(current_user.id))


@bp.route("/messages/<int:item_id>/<int:other_id>", methods=["GET", "POST"])
@login_required
def thread(item_id, other_id):
    if other_id == current_user.id:
        abort(400)
    item = Item.get(item_id) or abort(404)
    other = User.get(other_id) or abort(404)

    if item.user_id not in (current_user.id, other_id) and not current_user.is_admin:
        abort(403)

    form = MessageForm()
    if form.validate_on_submit():
        Message(
            item_id=item.id,
            sender_id=current_user.id,
            receiver_id=other.id,
            body=form.body.data.strip(),
        ).save()
        notify(other.id,
               f"New message from {current_user.name.split()[0]} about \"{item.title}\".",
               url_for("messages.thread", item_id=item.id, other_id=current_user.id))
        return redirect(url_for("messages.thread", item_id=item.id, other_id=other.id))

    msgs = [
        m for m in Message.find(item_id=item.id)
        if (m.sender_id == current_user.id and m.receiver_id == other.id)
        or (m.sender_id == other.id and m.receiver_id == current_user.id)
    ]
    msgs.sort(key=lambda m: m.created_at)

    for m in msgs:
        if m.sender_id == other.id and m.receiver_id == current_user.id and not m.is_read:
            m.is_read = True
            m.save()

    return render_template("messages/thread.html", item=item, other=other,
                           messages=msgs, threads=_user_threads(current_user.id), form=form)
