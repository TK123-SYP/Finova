"""Streamlit session authentication with local role-based access control."""

import base64
import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Iterable, Mapping

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from utils.styling import render_finova_logo


ROLES = ("Viewer", "Analyst", "Admin")
PBKDF2_ITERATIONS = 600_000
MIN_PASSWORD_LENGTH = 12
LOCAL_AUTH_PATH = Path(__file__).resolve().parents[1] / ".streamlit" / "auth_users.json"


@dataclass(frozen=True)
class AuthUser:
    username: str
    password_hash: str
    role: str


def hash_password(password: str) -> str:
    """Create a PBKDF2-SHA256 password hash suitable for secrets configuration."""
    if len(password) < MIN_PASSWORD_LENGTH or len(password) > 200:
        raise ValueError("Password must contain 12-200 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return (
        f"pbkdf2_sha256${PBKDF2_ITERATIONS}"
        f"${base64.urlsafe_b64encode(salt).decode('ascii').rstrip('=')}"
        f"${base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')}"
    )


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a PBKDF2-SHA256 password hash."""
    try:
        algorithm, iterations_text, salt_text, digest_text = password_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_text)
        if iterations < 100_000 or iterations > 10_000_000:
            return False
        salt = base64.urlsafe_b64decode(salt_text + "=" * (-len(salt_text) % 4))
        expected = base64.urlsafe_b64decode(digest_text + "=" * (-len(digest_text) % 4))
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            iterations,
        )
        return hmac.compare_digest(actual, expected)
    except (TypeError, ValueError, UnicodeEncodeError):
        return False


def _normalize_users(raw_users: Iterable[Mapping[str, object]]) -> list[AuthUser]:
    users: list[AuthUser] = []
    seen: set[str] = set()
    for raw_user in raw_users:
        username = str(raw_user.get("username") or "").strip()
        password_hash = str(raw_user.get("password_hash") or "")
        role = str(raw_user.get("role") or "")
        if not username or username in seen:
            continue
        if role not in ROLES or not password_hash:
            continue
        seen.add(username)
        users.append(AuthUser(username, password_hash, role))
    return users


def get_auth_users() -> list[AuthUser]:
    """Load password-hashed users from environment JSON or Streamlit secrets."""
    users_json = os.getenv("FINOVA_AUTH_USERS_JSON", "").strip()
    if users_json:
        try:
            raw_users = json.loads(users_json)
            if isinstance(raw_users, list):
                return _normalize_users(raw_users)
        except json.JSONDecodeError:
            return []

    try:
        raw_users = st.secrets["auth"]["users"]
    except (KeyError, TypeError, StreamlitSecretNotFoundError):
        raw_users = None

    if raw_users is not None:
        configured_users = _normalize_users(raw_users)
        if configured_users:
            return configured_users

    try:
        local_users = json.loads(LOCAL_AUTH_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(local_users, list):
        return []
    return _normalize_users(local_users)


def get_local_auth_users() -> list[AuthUser]:
    """Load users only from the local account file."""
    try:
        local_users = json.loads(LOCAL_AUTH_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(local_users, list):
        return []
    return _normalize_users(local_users)


def is_external_auth_configured() -> bool:
    """Return whether environment or Streamlit secrets take precedence over local users."""
    if os.getenv("FINOVA_AUTH_USERS_JSON", "").strip():
        return True
    try:
        raw_users = st.secrets["auth"]["users"]
    except (KeyError, TypeError, StreamlitSecretNotFoundError):
        raw_users = None
    return isinstance(raw_users, (list, tuple)) and bool(raw_users)


def _write_local_auth_users(users: Iterable[AuthUser]) -> None:
    LOCAL_AUTH_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: str | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=LOCAL_AUTH_PATH.parent,
            prefix=f".{LOCAL_AUTH_PATH.name}.",
            suffix=".tmp",
            delete=False,
        ) as auth_file:
            temporary_path = auth_file.name
            json.dump(
                [
                    {
                        "username": user.username,
                        "password_hash": user.password_hash,
                        "role": user.role,
                    }
                    for user in users
                ],
                auth_file,
                indent=2,
            )
            auth_file.write("\n")
            auth_file.flush()
            os.fsync(auth_file.fileno())
        os.replace(temporary_path, LOCAL_AUTH_PATH)
    finally:
        if temporary_path:
            try:
                Path(temporary_path).unlink(missing_ok=True)
            except OSError:
                pass


def add_local_user(username: str, password: str, role: str) -> None:
    """Add or replace a local user while preserving every other local account."""
    require_role("Admin")
    normalized_username = username.strip()
    if not 3 <= len(normalized_username) <= 100:
        raise ValueError("Username must contain 3-100 characters.")
    if role not in ROLES:
        raise ValueError("Choose a valid Finova role.")

    users = get_local_auth_users()
    if any(user.username == normalized_username for user in users):
        raise ValueError("A local account with this username already exists.")
    users.append(
        AuthUser(normalized_username, hash_password(password), role)
    )
    _write_local_auth_users(users)


def update_local_user(
    username: str,
    *,
    role: str | None = None,
    password: str | None = None,
) -> None:
    """Update a local user's role or password."""
    require_role("Admin")
    if role is not None and role not in ROLES:
        raise ValueError("Choose a valid Finova role.")

    users = get_local_auth_users()
    matched = next((user for user in users if user.username == username), None)
    if matched is None:
        raise ValueError("The selected local account no longer exists.")

    if role is not None and role != "Admin" and matched.role == "Admin":
        admin_count = sum(user.role == "Admin" for user in users)
        if admin_count <= 1:
            raise ValueError("At least one local Admin account must remain.")

    authenticated_user = get_authenticated_user()
    if (
        authenticated_user is not None
        and authenticated_user.username == username
        and role is not None
        and role != authenticated_user.role
    ):
        raise ValueError("You cannot change the role of the account currently signed in.")

    updated_password_hash = (
        hash_password(password) if password is not None else matched.password_hash
    )
    updated_users = [
        AuthUser(
            user.username,
            updated_password_hash if user.username == username else user.password_hash,
            role if role is not None and user.username == username else user.role,
        )
        for user in users
    ]
    _write_local_auth_users(updated_users)


def delete_local_user(username: str) -> None:
    """Delete a local user unless it is the final Admin or current session."""
    require_role("Admin")
    if get_authenticated_user() is not None:
        if get_authenticated_user().username == username:
            raise ValueError("You cannot delete the account currently signed in.")

    users = get_local_auth_users()
    matched = next((user for user in users if user.username == username), None)
    if matched is None:
        raise ValueError("The selected local account no longer exists.")
    if matched.role == "Admin" and sum(user.role == "Admin" for user in users) <= 1:
        raise ValueError("At least one local Admin account must remain.")
    _write_local_auth_users(
        [user for user in users if user.username != username]
    )


def create_initial_admin(username: str, password: str, confirmation: str) -> None:
    """Create the local first Admin exactly once; only the password hash is persisted."""
    normalized_username = username.strip()
    if not 3 <= len(normalized_username) <= 100:
        raise ValueError("Username must contain 3-100 characters.")
    if password != confirmation:
        raise ValueError("The password confirmation does not match.")

    password_hash = hash_password(password)
    user_data = [
        {
            "username": normalized_username,
            "password_hash": password_hash,
            "role": "Admin",
        }
    ]
    LOCAL_AUTH_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        with LOCAL_AUTH_PATH.open("x", encoding="utf-8") as auth_file:
            json.dump(user_data, auth_file, indent=2)
            auth_file.write("\n")
    except FileExistsError as error:
        raise ValueError(
            "An Admin account has already been configured. Sign in instead."
        ) from error


def credentials_match(
    submitted_username: str,
    submitted_password: str,
    users: Iterable[AuthUser],
) -> AuthUser | None:
    """Return the matching configured user, or None."""
    for user in users:
        if hmac.compare_digest(submitted_username, user.username):
            if verify_password(submitted_password, user.password_hash):
                return user
    return None


def get_authenticated_user() -> AuthUser | None:
    raw_user = st.session_state.get("finova_user")
    if not isinstance(raw_user, dict):
        return None
    username = str(raw_user.get("username") or "")
    role = str(raw_user.get("role") or "")
    if username and role in ROLES:
        return AuthUser(username, "", role)
    return None


def has_role(*allowed_roles: str) -> bool:
    user = get_authenticated_user()
    return user is not None and user.role in allowed_roles


def require_role(*allowed_roles: str) -> None:
    """Raise before a mutation if the current server-side session lacks the role."""
    if not allowed_roles:
        raise ValueError("At least one allowed role is required.")
    if not has_role(*allowed_roles):
        raise PermissionError("You do not have permission to perform this action.")


def require_authentication() -> AuthUser:
    """Render the sign-in gate and return the authenticated local user."""
    authenticated_user = get_authenticated_user()
    if authenticated_user is not None:
        return authenticated_user

    logo_columns = st.columns([1, 2, 1])
    with logo_columns[1]:
        render_finova_logo(width=280)

    users = get_auth_users()
    if not users:
        st.subheader("Set up Finova administrator")
        st.info(
            "Create the first Admin account. A salted password hash will be saved "
            "locally; your password itself is not stored."
        )
        with st.form("finova_initial_admin"):
            username = st.text_input("Admin username", max_chars=100)
            password = st.text_input(
                "Admin password",
                type="password",
                max_chars=200,
                help="Use at least 12 characters.",
            )
            confirmation = st.text_input(
                "Confirm admin password",
                type="password",
                max_chars=200,
            )
            submitted = st.form_submit_button(
                "Create Admin account",
                type="primary",
            )
        if submitted:
            try:
                create_initial_admin(username, password, confirmation)
            except (OSError, ValueError) as error:
                st.error(str(error))
            else:
                st.session_state["finova_user"] = {
                    "username": username.strip(),
                    "role": "Admin",
                }
                st.success("Admin account created.")
                st.rerun()
        st.stop()

    st.subheader("Finova sign in")
    with st.form("finova_login"):
        username = st.text_input("Username", max_chars=100)
        password = st.text_input("Password", type="password", max_chars=200)
        submitted = st.form_submit_button("Sign in", type="primary")

    if submitted:
        matched_user = credentials_match(username.strip(), password, users)
        if matched_user is not None:
            st.session_state["finova_user"] = {
                "username": matched_user.username,
                "role": matched_user.role,
            }
            st.success("Signed in successfully.")
            st.rerun()
        st.error("The username or password is incorrect.")

    st.stop()
