"""
routes/auth.py - Register, log in, log out, profile (Firestore-backed).
"""
from urllib.parse import urlparse

from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_user, logout_user, login_required, current_user

from forms import RegisterForm, LoginForm, ProfileForm
from models import User
from utils import notify

bp = Blueprint("auth", __name__)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    form = RegisterForm()
    if form.validate_on_submit():
        dept = form.department.data or None
        dept_admin = None
        if dept:
            dept_admin = User.find_one(
                role="admin", designation="Faculty", department=dept, is_active=True
            )

        user = User(
            name=form.name.data.strip(),
            usn=form.usn.data,
            department=dept,
            email=form.email.data,
            phone=form.phone.data or None,
            role="student",
            is_approved=(dept_admin is None),
        )
        user.set_password(form.password.data)
        user.save()

        if dept_admin:
            notify(dept_admin.id,
                   f"New student registration: {user.name} ({user.usn}, {dept} Dept) is awaiting your approval.",
                   url_for("admin.users"))
            flash(f"Account created! Waiting for {dept_admin.name} ({dept} Dept) to approve your registration.", "info")
        else:
            flash("Account created! Please log in.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("admin.dashboard") if current_user.is_admin else url_for("main.dashboard"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.find_one(email=form.email.data.strip().lower())
        if user is None or not user.check_password(form.password.data):
            flash("Invalid e-mail or password.", "danger")
        elif not user.is_approved:
            flash("Your registration is pending approval from your department faculty admin.", "warning")
        elif not user.is_active:
            flash("Your account has been blocked. Please contact the admin office.", "danger")
        else:
            login_user(user, remember=form.remember.data)
            flash(f"Welcome, {user.name.split()[0]}!", "success")
            next_page = request.args.get("next", "")
            if not next_page or next_page == "/" or urlparse(next_page).netloc or not next_page.startswith("/"):
                next_page = url_for("admin.dashboard") if user.is_admin else url_for("main.dashboard")
            return redirect(next_page)
    return render_template("auth/login.html", form=form)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("main.index"))


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    form = ProfileForm(obj=current_user)
    if form.validate_on_submit():
        current_user.name = form.name.data.strip()
        current_user.phone = form.phone.data or None
        if form.new_password.data:
            if not current_user.check_password(form.current_password.data or ""):
                flash("Current password is incorrect. Password not changed.", "danger")
                return render_template("auth/profile.html", form=form)
            current_user.set_password(form.new_password.data)
        current_user.save()
        flash("Profile updated.", "success")
        return redirect(url_for("auth.profile"))
    return render_template("auth/profile.html", form=form)
