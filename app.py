"""
app.py - Entry point of ReClaim (Flask + Firebase Cloud Firestore + Cloudinary).

Run locally with:   python app.py
Then open:          http://127.0.0.1:5000
"""
import os

from flask import Flask, render_template
from flask_login import current_user

from config import Config, DEFAULT_CATEGORIES, CAMPUS_LOCATIONS
from extensions import csrf, login_manager
from firestore_db import init_store


def create_app(test_config=None):
    """Application factory: builds and configures the Flask app."""
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.config["INSTANCE_DIR"], exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    # Attach extensions & Firebase Cloud Firestore store
    csrf.init_app(app)
    login_manager.init_app(app)
    init_store(app)

    register_blueprints(app)
    register_template_helpers(app)
    register_error_pages(app)

    # Seed default categories if the Firestore collection is empty
    with app.app_context():
        seed_default_categories()

    # Pre-load AI models in background so the first Lost/Found submit is instant
    if app.config.get("ENABLE_AI") and not app.config.get("TESTING"):
        if not app.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
            import matching
            matching.warmup_models(app)

    return app


@login_manager.user_loader
def load_user(user_id):
    """Flask-Login calls this to load the logged-in user from Firestore."""
    from models import User
    return User.get(int(user_id))


def register_blueprints(app):
    """Each feature lives in its own file inside routes/."""
    from routes.main import bp as main_bp
    from routes.auth import bp as auth_bp
    from routes.items import bp as items_bp
    from routes.matches import bp as matches_bp
    from routes.messages import bp as messages_bp
    from routes.claims import bp as claims_bp
    from routes.admin import bp as admin_bp
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(items_bp)
    app.register_blueprint(matches_bp)
    app.register_blueprint(messages_bp)
    app.register_blueprint(claims_bp)
    app.register_blueprint(admin_bp)


def register_template_helpers(app):
    """Values and filters available in every Jinja template."""

    @app.context_processor
    def inject_globals():
        unread_notes = 0
        unread_msgs = 0
        recent_notes = []
        if current_user.is_authenticated:
            from models import Notification, Message
            my_notes = sorted(
                Notification.find(user_id=current_user.id),
                key=lambda n: n.created_at,
                reverse=True,
            )
            unread_notes = sum(1 for n in my_notes if not n.is_read)
            recent_notes = my_notes[:5]
            unread_msgs = len(Message.find(receiver_id=current_user.id, is_read=False))
        from routes.items import can_view_photo
        return {
            "unread_notes": unread_notes,
            "unread_msgs": unread_msgs,
            "recent_notes": recent_notes,
            "campus_locations": CAMPUS_LOCATIONS,
            "tagline": "Lost it? ReClaim it.",
            "endpoint_exists": lambda name: name in app.view_functions,
            "can_view_photo": lambda item: can_view_photo(item, current_user),
        }

    @app.template_filter("nicedate")
    def nicedate(value):
        return value.strftime("%d %b %Y") if value else ""

    @app.template_filter("nicetime")
    def nicetime(value):
        return value.strftime("%d %b %Y, %I:%M %p") if value else ""

    @app.template_filter("timeago")
    def timeago(value):
        if not value:
            return ""
        from datetime import datetime
        secs = max(0, int((datetime.now() - value).total_seconds()))
        if secs < 60:
            return "Just now"
        if secs < 3600:
            return f"{secs // 60}m ago"
        if secs < 86400:
            return f"{secs // 3600}h ago"
        if secs < 604800:
            return f"{secs // 86400}d ago"
        return value.strftime("%d %b %Y")


def register_error_pages(app):
    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/error.html", code=403,
                               message="You are not allowed to view this page."), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/error.html", code=404,
                               message="Page not found."), 404

    @app.errorhandler(413)
    def too_large(e):
        return render_template("errors/error.html", code=413,
                               message="File too large. Photos must be under 5 MB."), 413


def seed_default_categories():
    """Insert the default categories if the Firestore collection is empty."""
    from models import Category
    if Category.count() == 0:
        for name, sensitive in DEFAULT_CATEGORIES:
            Category(name=name, is_sensitive=sensitive).save()


if __name__ == "__main__":
    create_app().run(debug=True)
