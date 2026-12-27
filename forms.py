"""
forms.py - All web forms (Flask-WTF).

Flask-WTF adds a hidden CSRF token to every form and checks it on submit.
Validation here runs on the SERVER, so it cannot be skipped by the browser.
"""
import re
from datetime import date

from flask import current_app
from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileAllowed
from wtforms import (StringField, PasswordField, TextAreaField, SelectField,
                     DateField, BooleanField, SubmitField)
from wtforms.validators import (DataRequired, Email, Length, EqualTo, Optional,
                                Regexp, ValidationError)

from config import CAMPUS_LOCATIONS


# ------------------------------------------------------------------
# Reusable validators
# ------------------------------------------------------------------
def strong_password(form, field):
    """At least 8 characters with at least one letter and one digit."""
    pw = field.data or ""
    if len(pw) < 8 or not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        raise ValidationError("Password must be at least 8 characters and contain letters and numbers.")


PHONE_RULE = Regexp(r"^[6-9]\d{9}$", message="Enter a valid 10-digit mobile number.")


# ------------------------------------------------------------------
# Auth forms
# ------------------------------------------------------------------
DEPARTMENTS = ["AI-DS", "AI-ML", "ISE", "CSE"]


class RegisterForm(FlaskForm):
    name = StringField("Full name", validators=[DataRequired(), Length(2, 100)])
    usn = StringField("USN", validators=[DataRequired(), Length(5, 20)])
    department = SelectField("Department", choices=[(d, f"{d} Dept") for d in DEPARTMENTS],
                             validators=[Optional()])
    email = StringField("College e-mail", validators=[DataRequired(), Email(), Length(max=120)])
    phone = StringField("Mobile (optional, kept private)", validators=[Optional(), PHONE_RULE])
    password = PasswordField("Password", validators=[DataRequired(), strong_password])
    confirm = PasswordField("Confirm password",
                            validators=[DataRequired(), EqualTo("password", "Passwords do not match.")])
    submit = SubmitField("Create account")

    def validate_usn(self, field):
        field.data = field.data.strip().upper()
        if not re.match(current_app.config["USN_REGEX"], field.data):
            raise ValidationError("Invalid USN format (example: 1RV21CS001).")
        from models import User
        if User.find_one(usn=field.data):
            raise ValidationError("This USN is already registered.")

    def validate_email(self, field):
        field.data = field.data.strip().lower()
        domain = current_app.config["COLLEGE_EMAIL_DOMAIN"]
        if not field.data.endswith("@" + domain):
            raise ValidationError(f"Please use your college e-mail (@{domain}).")
        from models import User
        if User.find_one(email=field.data):
            raise ValidationError("This e-mail is already registered.")


class LoginForm(FlaskForm):
    email = StringField("College e-mail", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    remember = BooleanField("Remember me")
    submit = SubmitField("Log in")


class ProfileForm(FlaskForm):
    name = StringField("Full name", validators=[DataRequired(), Length(2, 100)])
    phone = StringField("Mobile (optional, kept private)", validators=[Optional(), PHONE_RULE])
    current_password = PasswordField("Current password (needed only to change password)")
    new_password = PasswordField("New password", validators=[Optional(), strong_password])
    submit = SubmitField("Save changes")


# ------------------------------------------------------------------
# Item form (used for both lost and found)
# ------------------------------------------------------------------
class ItemForm(FlaskForm):
    title = StringField("Title", validators=[DataRequired(), Length(3, 100)],
                        render_kw={"placeholder": "e.g. Black HP laptop charger"})
    description = TextAreaField("Description", validators=[DataRequired(), Length(10, 1000)],
                                render_kw={"rows": 4,
                                           "placeholder": "Colour, brand, size, stickers, contents..."})
    category = SelectField("Category", coerce=int, validators=[DataRequired()])
    location = SelectField("Campus location", choices=[(l, l) for l in CAMPUS_LOCATIONS],
                           validators=[DataRequired()])
    item_date = DateField("Date", validators=[DataRequired()], default=date.today)
    photo = FileField("Photo", validators=[FileAllowed(["jpg", "jpeg", "png", "webp"],
                                                       "Only JPG, PNG or WEBP images.")])
    # Found items only: secret question + faculty admin the item was handed over to
    handed_over_to = SelectField("Handed over to", coerce=int, validators=[Optional()])
    secret_question = StringField("Secret question for the owner", validators=[Optional(), Length(5, 200)],
                                  render_kw={"placeholder": "e.g. What sticker is on the back?"})
    secret_answer = StringField("Answer (only you and the admin can see this)",
                                validators=[Optional(), Length(1, 200)])
    submit = SubmitField("Submit")

    def validate_item_date(self, field):
        if field.data and field.data > date.today():
            raise ValidationError("Date cannot be in the future.")


# ------------------------------------------------------------------
# Messaging, matching, claims
# ------------------------------------------------------------------
class MessageForm(FlaskForm):
    body = TextAreaField("Message", validators=[DataRequired(), Length(1, 1000)],
                         render_kw={"rows": 2, "placeholder": "Type a message..."})
    submit = SubmitField("Send")


class FoundThisForm(FlaskForm):
    body = TextAreaField("Message to the owner", validators=[DataRequired(), Length(5, 1000)],
                         render_kw={"rows": 3,
                                    "placeholder": "Where/when did you find it? Where is it now?"})
    submit = SubmitField("Alert the owner")


class ClaimForm(FlaskForm):
    answer = StringField("Your answer", validators=[DataRequired(), Length(1, 200)])
    lost_item = SelectField("Link to your lost post (optional)", coerce=int, validators=[Optional()])
    submit = SubmitField("Submit claim")


class OTPForm(FlaskForm):
    otp = StringField("Claimant's OTP", validators=[DataRequired(),
                      Regexp(r"^\d{6}$", message="OTP must be 6 digits.")])
    submit = SubmitField("Verify & mark Returned")


class DecisionForm(FlaskForm):
    admin_note = StringField("Note (optional)", validators=[Optional(), Length(max=300)])


class CategoryForm(FlaskForm):
    name = StringField("Category name", validators=[DataRequired(), Length(2, 50)])
    is_sensitive = BooleanField("Sensitive (hide photo publicly, e.g. ID card)")
    submit = SubmitField("Save")


class EmptyForm(FlaskForm):
    """Used for small POST buttons (delete, hide, etc.) - just carries the CSRF token."""
    submit = SubmitField("Submit")
