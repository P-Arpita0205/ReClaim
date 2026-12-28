"""
routes/items.py - Report lost/found items, browse with search + filters,
item detail, edit, delete and the permission-checked photo route (Firestore + Cloudinary).
"""
import io
import math
from datetime import datetime

from flask import (Blueprint, render_template, redirect, url_for, flash, request,
                   abort, send_file, current_app)
from flask_login import login_required, current_user

from forms import ItemForm, EmptyForm, FoundThisForm, MessageForm
from models import Item, Category, Claim, User
from config import ITEM_STATUSES, CAMPUS_LOCATIONS, STATUS_OPEN, STATUS_MATCHED, STATUS_RETURNED
from utils import student_required, save_image, delete_image, read_image_bytes, notify
import matching

bp = Blueprint("items", __name__)


class SimplePage:
    """Lightweight pagination object compatible with listing.html."""
    def __init__(self, items, page, per_page, total):
        self.items = items
        self.page = page
        self.per_page = per_page
        self.total = total
        self.pages = max(1, math.ceil(total / per_page)) if total else 0
        self.has_prev = page > 1
        self.has_next = page < self.pages
        self.prev_num = page - 1
        self.next_num = page + 1

    def iter_pages(self):
        return list(range(1, self.pages + 1))


def can_view_photo(item, user):
    if not item.image_path or not user.is_authenticated:
        return False
    if not item.is_sensitive:
        return True
    if user.is_admin or user.id == item.user_id:
        return True
    return any(
        c.status in ("Approved", "Completed")
        for c in Claim.find(found_item_id=item.id, claimant_id=user.id)
    )


def get_visible_item(item_id):
    item = Item.get(item_id) or abort(404)
    if item.is_removed and not (current_user.is_admin or current_user.id == item.user_id):
        abort(404)
    return item


def fill_category_choices(form):
    cats = sorted(Category.all(), key=lambda c: c.name.lower())
    form.category.choices = [(c.id, c.name) for c in cats]


def fill_faculty_choices(form):
    """Only active faculty admins appear in the 'Handed over to' dropdown."""
    faculty = sorted(
        User.find(role="admin", designation="Faculty", is_active=True),
        key=lambda u: u.name.lower(),
    )
    form.handed_over_to.choices = [(0, "-- Select faculty --")] + [
        (u.id, f"{u.name} ({u.designation}, {u.department} Dept)") for u in faculty
    ]
    return [u.id for u in faculty]


@bp.route("/report/<item_type>", methods=["GET", "POST"])
@login_required
@student_required
def report(item_type):
    if item_type not in ("lost", "found"):
        abort(404)
    form = ItemForm()
    fill_category_choices(form)
    faculty_ids = fill_faculty_choices(form)

    if form.validate_on_submit():
        photo = form.photo.data
        has_photo = bool(photo and photo.filename)

        errors = []
        handed_id = None
        if item_type == "found":
            if not has_photo:
                errors.append("A photo is required for found items.")
            if not (form.secret_question.data and form.secret_answer.data):
                errors.append("Please set a secret question and answer to verify the real owner.")
            if faculty_ids:
                if form.handed_over_to.data not in faculty_ids:
                    errors.append("Please select the faculty member this item was handed over to.")
                else:
                    handed_id = form.handed_over_to.data
        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("items/report.html", form=form, item_type=item_type)

        image_ref, public_id = None, None
        if has_photo:
            try:
                image_ref, public_id = save_image(photo)
            except ValueError as e:
                flash(str(e), "danger")
                return render_template("items/report.html", form=form, item_type=item_type)

        item = Item(
            user_id=current_user.id,
            item_type=item_type,
            title=form.title.data.strip(),
            description=form.description.data.strip(),
            category_id=form.category.data,
            location=form.location.data,
            item_date=form.item_date.data,
            image_path=image_ref,
            image_public_id=public_id,
            secret_question=form.secret_question.data.strip() if item_type == "found" else None,
            secret_answer=form.secret_answer.data.strip() if item_type == "found" else None,
            handed_over_to_id=handed_id,
        ).save()

        if handed_id:
            notify(handed_id,
                   f"A found item \"{item.title}\" was handed over to you by {current_user.name} ({current_user.usn}).",
                   url_for("items.detail", item_id=item.id))

        found_count, bg_started = matching.process_item_async(item, base_url=request.url_root)
        flash(f"Your {item_type} item was posted.", "success")
        if found_count:
            flash(f"AI found {found_count} possible match(es)! Check them below.", "info")
        elif bg_started:
            flash("AI matching is scanning photos and descriptions in the background.", "info")
        return redirect(url_for("items.detail", item_id=item.id))

    return render_template("items/report.html", form=form, item_type=item_type)


@bp.route("/items")
@login_required
def listing():
    args = request.args
    rows = Item.find(is_removed=False)

    q = args.get("q", "").strip().lower()
    if q:
        rows = [i for i in rows if q in i.title.lower() or q in i.description.lower()]
    if args.get("type") in ("lost", "found"):
        rows = [i for i in rows if i.item_type == args["type"]]
    cat_filter = args.get("category", type=int)
    if cat_filter:
        rows = [i for i in rows if i.category_id == cat_filter]
    if args.get("location") in CAMPUS_LOCATIONS:
        rows = [i for i in rows if i.location == args["location"]]

    status = args.get("status", "active")
    if status in ITEM_STATUSES:
        rows = [i for i in rows if i.status == status]
    elif status == "active":
        rows = [i for i in rows if i.status != STATUS_RETURNED]

    for key, op in (("date_from", "ge"), ("date_to", "le")):
        try:
            d = datetime.strptime(args.get(key, ""), "%Y-%m-%d").date()
            rows = [i for i in rows if (i.item_date >= d if op == "ge" else i.item_date <= d)]
        except ValueError:
            pass

    sort = args.get("sort", "newest")
    rows.sort(key=lambda i: i.created_at, reverse=(sort != "oldest"))

    per_page = current_app.config["ITEMS_PER_PAGE"]
    page_num = max(1, args.get("page", 1, type=int))
    start = (page_num - 1) * per_page
    page = SimplePage(rows[start:start + per_page], page_num, per_page, len(rows))

    categories = sorted(Category.all(), key=lambda c: c.name.lower())
    return render_template("items/listing.html", page=page, categories=categories,
                           statuses=ITEM_STATUSES, status=status, sort=sort, args=args)


@bp.route("/items/<int:item_id>")
@login_required
def detail(item_id):
    item = get_visible_item(item_id)
    is_owner = current_user.id == item.user_id

    my_claim = None
    if not item.is_lost:
        my_claims = sorted(
            Claim.find(found_item_id=item.id, claimant_id=current_user.id),
            key=lambda c: c.created_at,
            reverse=True,
        )
        my_claim = my_claims[0] if my_claims else None

    top_matches = matching.top_matches_for(item, current_user) if (is_owner or current_user.is_admin) else []
    return render_template("items/detail.html", item=item, is_owner=is_owner,
                           my_claim=my_claim, top_matches=top_matches,
                           empty_form=EmptyForm(), found_form=FoundThisForm(),
                           message_form=MessageForm())


@bp.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
@login_required
def edit(item_id):
    item = get_visible_item(item_id)
    if current_user.id != item.user_id:
        abort(403)
    if item.status not in (STATUS_OPEN, STATUS_MATCHED):
        flash("This item can no longer be edited.", "warning")
        return redirect(url_for("items.detail", item_id=item.id))

    form = ItemForm(obj=item)
    fill_category_choices(form)
    faculty_ids = fill_faculty_choices(form)
    if request.method == "GET":
        form.category.data = item.category_id
        form.handed_over_to.data = item.handed_over_to_id or 0

    if form.validate_on_submit():
        if not item.is_lost:
            if not (form.secret_question.data and form.secret_answer.data):
                flash("Found items need a secret question and answer.", "danger")
                return render_template("items/report.html", form=form, item_type=item.item_type, item=item)
            if faculty_ids and form.handed_over_to.data not in faculty_ids:
                flash("Please select the faculty member this item was handed over to.", "danger")
                return render_template("items/report.html", form=form, item_type=item.item_type, item=item)

        photo = form.photo.data
        if photo and photo.filename:
            try:
                new_ref, new_pub = save_image(photo)
            except ValueError as e:
                flash(str(e), "danger")
                return render_template("items/report.html", form=form, item_type=item.item_type, item=item)
            delete_image(item.image_path, item.image_public_id)
            item.image_path = new_ref
            item.image_public_id = new_pub

        item.title = form.title.data.strip()
        item.description = form.description.data.strip()
        item.category_id = form.category.data
        item.location = form.location.data
        item.item_date = form.item_date.data
        if not item.is_lost:
            item.secret_question = form.secret_question.data.strip()
            item.secret_answer = form.secret_answer.data.strip()
            if faculty_ids:
                item.handed_over_to_id = form.handed_over_to.data
        item.save()

        matching.process_item_async(item, base_url=request.url_root)
        flash("Item updated.", "success")
        return redirect(url_for("items.detail", item_id=item.id))

    return render_template("items/report.html", form=form, item_type=item.item_type, item=item)


@bp.route("/items/<int:item_id>/delete", methods=["POST"])
@login_required
def delete(item_id):
    item = get_visible_item(item_id)
    if current_user.id != item.user_id:
        abort(403)
    if item.status not in (STATUS_OPEN, STATUS_MATCHED):
        flash("Items with an active claim cannot be deleted.", "warning")
        return redirect(url_for("items.detail", item_id=item.id))
    if EmptyForm().validate_on_submit():
        item.is_removed = True
        item.save()
        flash("Your post was deleted.", "info")
    return redirect(url_for("main.dashboard"))


@bp.route("/image/<int:item_id>")
@login_required
def image(item_id):
    """Serves images after server-side permission checks (never leaks sensitive Cloudinary URLs)."""
    item = get_visible_item(item_id)
    if not can_view_photo(item, current_user):
        abort(403)
    raw = read_image_bytes(item.image_path)
    if not raw:
        abort(404)
    response = send_file(io.BytesIO(raw), mimetype="image/jpeg")
    response.headers["Cache-Control"] = "private, max-age=3600"
    return response
