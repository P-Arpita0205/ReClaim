"""
extensions.py - Flask extension objects.

They are created here (without an app) and attached to the app inside
create_app(). This avoids circular imports between modules.
"""
from flask_login import LoginManager
from flask_wtf import CSRFProtect

csrf = CSRFProtect()

login_manager = LoginManager()
login_manager.login_view = "auth.login"           # where @login_required redirects
login_manager.login_message = "Please log in to continue."
login_manager.login_message_category = "warning"
