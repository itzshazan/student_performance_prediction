import os

import requests as http_requests
from flask import flash, redirect, session, url_for
from werkzeug.security import generate_password_hash

import config
from core.extensions import db
from models.entities import User
from services.id_service import generate_student_id


def _email_aliases(email):
    """Generate comparable aliases for provider-transformed email values."""
    if not isinstance(email, str):
        return set()

    base = email.strip().lower()
    if not base:
        return set()

    aliases = {base}

    ext_marker = "#ext#"
    if ext_marker in base:
        prefix = base.split(ext_marker, 1)[0]
        if "_" in prefix:
            split_at = prefix.rfind("_")
            guessed = f"{prefix[:split_at]}@{prefix[split_at + 1:]}"
            if "@" in guessed:
                aliases.add(guessed)

    local, _, domain = base.partition("@")
    if "#" in local and domain:
        guessed = f"{local.split('#')[-1]}@{domain}"
        if "@" in guessed:
            aliases.add(guessed)

    return aliases


def get_google_provider_cfg():
    """Fetch Google's OpenID Connect discovery document."""
    try:
        resp = http_requests.get(config.GOOGLE_DISCOVERY_URL, timeout=10)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        print(f"[OAUTH SERVICE ERROR] Failed to fetch Google discovery URL: {e}")
        raise


def get_oauth_redirect_uri(endpoint_name, use_common_base=True):
    """Build callback URL with optional explicit overrides from config."""
    if endpoint_name == "auth.google_callback":
        explicit_google_uri = getattr(config, "GOOGLE_REDIRECT_URI", "").strip()
        if explicit_google_uri:
            return explicit_google_uri

    if use_common_base:
        explicit_base = getattr(config, "OAUTH_REDIRECT_BASE_URL", "").strip().rstrip("/")
        if explicit_base:
            return f"{explicit_base}{url_for(endpoint_name)}"

    return url_for(endpoint_name, _external=True)


def social_login_user(provider, provider_id, name, email, picture):
    """Find or create a user from social OAuth data and set session. Returns redirect."""
    intended_role = session.pop("oauth_intended_role", "student")
    
    # 1. Check if this email is among the designated administrators
    # Supports comma-separated list of emails in .env
    admin_emails = [e.strip().lower() for e in (config.ADMIN_EMAIL or "").split(",") if e.strip()]
    email_aliases = _email_aliases(email)
    is_admin_email = any(admin in email_aliases for admin in admin_emails)
    
    # 2. Enforce strict role separation for SSO.
    # - Admin role requires admin-designated email.
    # - Student role must not use admin-designated email.
    if intended_role == "admin" and not is_admin_email:
        flash("Unauthorized: This account does not have administrator privileges.", "danger")
        return redirect(url_for("auth.login"))
    if intended_role == "student" and is_admin_email:
        flash("Unauthorized: This account is reserved for administrator access. Please login as Admin.", "danger")
        return redirect(url_for("auth.login"))

    user = User.query.filter_by(email=email).first()

    if user:
        # If the email matches ADMIN_EMAIL, ensure the role is 'admin' even if it was something else before
        if is_admin_email and user.role != "admin":
            user.role = "admin"
            db.session.commit()

        if picture and not user.profile_image_path:
            user.profile_image_path = picture
            db.session.commit()

        session.permanent = True
        session["user_id"] = user.id
        session["user_name"] = user.name
        session["role"] = user.role
        session["email"] = user.email
        session["class_name"] = user.class_name
        session["section"] = user.section
        session["student_id"] = user.student_id
        session["profile_picture"] = user.profile_image_path or picture or ""
        flash(f"Welcome back, {user.name}!", "success")
        if user.role == "admin":
            return redirect(url_for("admin.admin_dashboard"))
        return redirect(url_for("student.student_dashboard"))

    # Create new user
    # If the email matches ADMIN_EMAIL, they are an admin. Otherwise, they are a student.
    final_role = "admin" if is_admin_email else "student"
    
    student_id = generate_student_id()
    random_pw = generate_password_hash(os.urandom(24).hex())
    new_user = User(
        name=name,
        email=email,
        mobile="",
        password_hash=random_pw,
        role=final_role,
        class_name="CSE Core" if final_role == "student" else "Staff",
        section="A" if final_role == "student" else "None",
        student_id=student_id,
        is_verified=1,
        profile_image_path=picture or None,
    )
    db.session.add(new_user)
    db.session.commit()

    session.permanent = True
    session["user_id"] = new_user.id
    session["user_name"] = new_user.name
    session["role"] = new_user.role
    session["email"] = new_user.email
    session["class_name"] = new_user.class_name
    session["section"] = new_user.section
    session["student_id"] = new_user.student_id
    session["profile_picture"] = new_user.profile_image_path or ""
    flash(f"Welcome, {name}! Your account has been created via {provider}.", "success")
    
    if new_user.role == "admin":
        return redirect(url_for("admin.admin_dashboard"))
    return redirect(url_for("student.student_dashboard"))
