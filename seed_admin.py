"""
seed_admin.py - Create an admin or faculty admin account in Firebase Cloud Firestore.

Usage (interactive):
    python seed_admin.py

Usage (create the 4 default department faculty admins + demo students):
    python seed_admin.py --default-accounts
"""
import argparse
import getpass
import sys

from app import create_app
from models import User


def seed_default_accounts():
    """Create the 4 faculty admins + office admin + 4 student logins in Firestore."""
    faculty = [
        ("Office Admin", "ADMIN001", "admin@college.edu.in", None, None, None),
        ("Praveen", "FAC-AIDS-01", "praveen.aids@college.edu.in", "AI-DS", "Faculty", "AI-DS Block, Cabin 201"),
        ("Piyush", "FAC-AIML-02", "piyush.aiml@college.edu.in", "AI-ML", "Faculty", "AI-ML Block, Cabin 204"),
        ("Rohan", "FAC-ISE-03", "rohan.ise@college.edu.in", "ISE", "Faculty", "ISE Block, Cabin 108"),
        ("Abhi", "FAC-CSE-04", "abhi.cse@college.edu.in", "CSE", "Faculty", "CSE Block, Cabin 302"),
    ]
    for name, staff_id, email, dept, desig, cabin in faculty:
        u = User.find_one(email=email) or User.find_one(usn=staff_id) or User()
        u.name, u.usn, u.email = name, staff_id, email
        u.department, u.designation, u.cabin = dept, desig, cabin
        u.role, u.is_active, u.is_approved = "admin", True, True
        u.set_password("Admin@123")
        u.save()

    students = [
        ("Arpita", "1RV21CS001", "arpita.cse@college.edu.in", None, "CSE"),
        ("Ayesha", "1RV21AM002", "ayesha.aiml@college.edu.in", None, "AI-ML"),
        ("Umaymah", "1RV21IS003", "umaymah.ise@college.edu.in", None, "ISE"),
        ("Atheequa", "1RV21AD004", "atheequa.aids@college.edu.in", None, "AI-DS"),
    ]
    for name, usn, email, phone, dept in students:
        u = User.find_one(email=email) or User.find_one(usn=usn) or User()
        u.name, u.usn, u.email, u.phone, u.department = name, usn, email, phone, dept
        u.role, u.is_active, u.is_approved = "student", True, True
        u.set_password("Student@123")
        u.save()

    print("Seeded 5 admin accounts (Admin@123) and 4 student accounts (Student@123).")


def main():
    parser = argparse.ArgumentParser(description="Create ReClaim admin accounts in Firestore")
    parser.add_argument("--default-accounts", action="store_true",
                        help="Seed the 4 faculty admins, office admin, and 4 demo students")
    parser.add_argument("--name")
    parser.add_argument("--staff-id")
    parser.add_argument("--email")
    parser.add_argument("--department")
    parser.add_argument("--designation", default="Faculty")
    parser.add_argument("--cabin")
    parser.add_argument("--password")
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        if args.default_accounts:
            seed_default_accounts()
            return

        name = args.name or input("Admin name: ").strip()
        staff_id = (args.staff_id or input("Staff ID (e.g. FAC-CSE-04): ")).strip().upper()
        email = (args.email or input("Admin e-mail: ")).strip().lower()
        dept = args.department or input("Department (e.g. CSE, AI-DS, leave blank for general): ").strip() or None
        cabin = args.cabin or input("Cabin (e.g. CSE Block, Cabin 302, optional): ").strip() or None
        password = args.password or getpass.getpass("Password (min 8 chars): ")

        if not (name and staff_id and email) or len(password) < 8:
            sys.exit("Error: name, staff ID, email are required and password must be >= 8 chars.")

        existing = User.find_one(email=email) or User.find_one(usn=staff_id)
        u = existing or User(name=name, usn=staff_id, email=email)
        u.name = name
        u.department = dept
        u.designation = args.designation if dept else None
        u.cabin = cabin
        u.role = "admin"
        u.is_active = True
        u.is_approved = True
        u.set_password(password)
        u.save()
        print(f"Admin saved: {u.email} ({u.usn})")


if __name__ == "__main__":
    main()
