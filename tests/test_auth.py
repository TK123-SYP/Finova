import json
import os
import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch

from utils.auth import (
    AuthUser,
    credentials_match,
    create_initial_admin,
    add_local_user,
    delete_local_user,
    get_auth_users,
    hash_password,
    require_role,
    update_local_user,
    verify_password,
)


class AuthenticationTests(unittest.TestCase):
    def test_password_hash_round_trip_and_role_matching(self):
        password_hash = hash_password("strong-private-password")
        users = [
            AuthUser("finova-admin", password_hash, "Admin"),
            AuthUser("finova-viewer", password_hash, "Viewer"),
        ]

        self.assertTrue(verify_password("strong-private-password", password_hash))
        self.assertFalse(verify_password("wrong", password_hash))
        matched = credentials_match("finova-admin", "strong-private-password", users)
        self.assertEqual(matched.role, "Admin")
        self.assertIsNone(
            credentials_match("finova-admin", "wrong", users)
        )

    def test_cloud_users_load_from_streamlit_secrets_with_roles_and_hashes(self):
        password_hash = hash_password("strong-cloud-admin-password")
        configured_users = [
            {
                "username": "finova-admin",
                "password_hash": password_hash,
                "role": "Admin",
            },
            {
                "username": "finova-analyst",
                "password_hash": password_hash,
                "role": "Analyst",
            },
            {
                "username": "finova-viewer",
                "password_hash": password_hash,
                "role": "Viewer",
            },
        ]
        with (
            patch.dict(os.environ, {"FINOVA_AUTH_USERS_JSON": ""}),
            patch("utils.auth.st.secrets", {"auth": {"users": configured_users}}),
        ):
            users = get_auth_users()

        self.assertEqual(
            {user.username: user.role for user in users},
            {
                "finova-admin": "Admin",
                "finova-analyst": "Analyst",
                "finova-viewer": "Viewer",
            },
        )
        self.assertTrue(
            all(verify_password("strong-cloud-admin-password", user.password_hash) for user in users)
        )

    def test_database_role_permissions_require_an_authenticated_role(self):
        with patch("utils.auth.has_role", return_value=False):
            with self.assertRaises(PermissionError):
                require_role("Admin")
        with patch("utils.auth.has_role", return_value=True):
            require_role("Admin")

    def test_initial_admin_setup_persists_only_hash_and_is_one_time(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            auth_path = Path(temporary_directory) / "auth_users.json"
            with patch("utils.auth.LOCAL_AUTH_PATH", auth_path):
                create_initial_admin(
                    "finova-admin",
                    "another-strong-password",
                    "another-strong-password",
                )
                stored_text = auth_path.read_text(encoding="utf-8")
                stored_users = json.loads(stored_text)
                self.assertEqual(stored_users[0]["role"], "Admin")
                self.assertNotIn("another-strong-password", stored_text)
                self.assertTrue(
                    verify_password(
                        "another-strong-password",
                        stored_users[0]["password_hash"],
                    )
                )
                self.assertEqual(get_auth_users()[0].username, "finova-admin")
                with self.assertRaisesRegex(ValueError, "already been configured"):
                    create_initial_admin(
                        "second-admin",
                        "another-strong-password",
                        "another-strong-password",
                    )

    def test_initial_admin_setup_rejects_mismatch_and_short_password(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            auth_path = Path(temporary_directory) / "auth_users.json"
            with patch("utils.auth.LOCAL_AUTH_PATH", auth_path):
                with self.assertRaisesRegex(ValueError, "confirmation"):
                    create_initial_admin("finova-admin", "long-enough-password", "different")
                with self.assertRaisesRegex(ValueError, "12-200"):
                    create_initial_admin("finova-admin", "short", "short")
                self.assertFalse(auth_path.exists())

    def test_local_account_management_preserves_admin_and_password_hash(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            auth_path = Path(temporary_directory) / "auth_users.json"
            with (
                patch("utils.auth.LOCAL_AUTH_PATH", auth_path),
                patch("utils.auth.has_role", return_value=True),
                patch("utils.auth.get_authenticated_user", return_value=AuthUser("finova-admin", "", "Admin")),
            ):
                create_initial_admin(
                    "finova-admin",
                    "initial-admin-password",
                    "initial-admin-password",
                )
                add_local_user(
                    "finova-analyst",
                    "analyst-password",
                    "Analyst",
                )
                users = get_auth_users()
                self.assertEqual(
                    {user.username: user.role for user in users},
                    {
                        "finova-admin": "Admin",
                        "finova-analyst": "Analyst",
                    },
                )

                update_local_user(
                    "finova-analyst",
                    password="updated-analyst-password",
                )
                updated_users = get_auth_users()
                analyst = next(
                    user for user in updated_users
                    if user.username == "finova-analyst"
                )
                self.assertTrue(
                    verify_password(
                        "updated-analyst-password",
                        analyst.password_hash,
                    )
                )

                with self.assertRaisesRegex(ValueError, "At least one local Admin"):
                    update_local_user("finova-admin", role="Viewer")

                delete_local_user("finova-analyst")
                self.assertEqual(
                    [user.username for user in get_auth_users()],
                    ["finova-admin"],
                )


if __name__ == "__main__":
    unittest.main()
