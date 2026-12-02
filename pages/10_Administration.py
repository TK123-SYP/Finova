"""Local account administration and audit-event review."""

import sqlite3

import pandas as pd
import streamlit as st

from database.audit_db import get_audit_events, record_audit_event
from utils.auth import (
    ROLES,
    add_local_user,
    delete_local_user,
    get_authenticated_user,
    get_local_auth_users,
    has_role,
    is_external_auth_configured,
    update_local_user,
)
from utils.helpers import render_welcome_banner


def _audit_account_action(
    action: str,
    target: str,
    outcome: str = "Success",
    details: str = "",
) -> None:
    user = get_authenticated_user()
    if user is None:
        return
    record_audit_event(
        username=user.username,
        role=user.role,
        action=action,
        target=target,
        outcome=outcome,
        details=details,
    )


def render_administration() -> None:
    render_welcome_banner(
        "Administration",
        "Manage local accounts and review sensitive data-change activity.",
    )
    if not has_role("Admin"):
        st.error("Administrator access is required.")
        st.stop()

    if is_external_auth_configured():
        st.warning(
            "Environment or Streamlit secret users are active. Use the external "
            "identity configuration to manage those accounts."
        )
        st.info(
            "Local account changes can be made below for the local fallback file, "
            "but they do not apply while external authentication is active."
        )

    tabs = st.tabs(["Local accounts", "Audit log"])

    with tabs[0]:
        users = get_local_auth_users()
        if users:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Username": user.username,
                            "Role": user.role,
                        }
                        for user in users
                    ]
                ),
                hide_index=True,
                width="stretch",
            )
        else:
            st.info("No local accounts are configured.")

        st.subheader("Add local account")
        with st.form("add_local_account", clear_on_submit=True):
            username = st.text_input("Username", max_chars=100)
            password = st.text_input("Password", type="password", max_chars=200)
            confirmation = st.text_input(
                "Confirm password",
                type="password",
                max_chars=200,
            )
            role = st.selectbox("Role", ROLES)
            submitted = st.form_submit_button("Create account", type="primary")
        if submitted:
            if password != confirmation:
                st.error("The password confirmation does not match.")
                _audit_account_action(
                    "Create account",
                    username.strip() or "(missing username)",
                    "Failure",
                    "Password confirmation mismatch",
                )
            else:
                try:
                    add_local_user(username, password, role)
                except (OSError, ValueError) as error:
                    st.error(str(error))
                    _audit_account_action(
                        "Create account",
                        username.strip() or "(missing username)",
                        "Failure",
                        str(error),
                    )
                else:
                    st.success(f"Local account created: {username.strip()} ({role})")
                    _audit_account_action(
                        "Create account",
                        username.strip(),
                        details=f"Role={role}",
                    )
                    st.rerun()

        if users:
            st.subheader("Manage local account")
            current_user = get_authenticated_user()
            usernames = [user.username for user in users]
            selected_username = st.selectbox("Account", usernames)
            selected_user = next(
                user for user in users if user.username == selected_username
            )

            updated_role = st.selectbox(
                "Role",
                ROLES,
                index=ROLES.index(selected_user.role),
                key=f"role_{selected_username}",
            )
            if st.button("Update role", type="primary"):
                if (
                    current_user is not None
                    and current_user.username == selected_username
                    and updated_role != selected_user.role
                ):
                    st.error("You cannot change the role of the account currently signed in.")
                else:
                    try:
                        update_local_user(
                            selected_username,
                            role=updated_role,
                        )
                    except (OSError, ValueError) as error:
                        st.error(str(error))
                        _audit_account_action(
                            "Update account role",
                            selected_username,
                            "Failure",
                            str(error),
                        )
                    else:
                        st.success("Account role updated.")
                        _audit_account_action(
                            "Update account role",
                            selected_username,
                            details=f"Role={updated_role}",
                        )
                        st.rerun()

            with st.expander("Reset password"):
                with st.form(f"reset_password_{selected_username}"):
                    new_password = st.text_input(
                        "New password",
                        type="password",
                        max_chars=200,
                        key=f"new_password_{selected_username}",
                    )
                    new_confirmation = st.text_input(
                        "Confirm new password",
                        type="password",
                        max_chars=200,
                        key=f"new_confirmation_{selected_username}",
                    )
                    reset_submitted = st.form_submit_button(
                        "Reset password",
                        type="primary",
                    )
                if reset_submitted:
                    if new_password != new_confirmation:
                        st.error("The password confirmation does not match.")
                        _audit_account_action(
                            "Reset account password",
                            selected_username,
                            "Failure",
                            "Password confirmation mismatch",
                        )
                    else:
                        try:
                            update_local_user(
                                selected_username,
                                password=new_password,
                            )
                        except (OSError, ValueError) as error:
                            st.error(str(error))
                            _audit_account_action(
                                "Reset account password",
                                selected_username,
                                "Failure",
                                str(error),
                            )
                        else:
                            st.success("Password reset successfully.")
                            _audit_account_action(
                                "Reset account password",
                                selected_username,
                            )

            with st.expander("Delete account"):
                st.warning(
                    "Deleting a local account is permanent. "
                    "The final Admin and the currently signed-in account cannot be deleted."
                )
                confirmation = st.checkbox(
                    "I confirm that I want to delete this account.",
                    key=f"delete_confirmation_{selected_username}",
                )
                if st.button(
                    "Delete account",
                    type="secondary",
                    disabled=not confirmation,
                    key=f"delete_{selected_username}",
                ):
                    try:
                        delete_local_user(selected_username)
                    except (OSError, ValueError) as error:
                        st.error(str(error))
                        _audit_account_action(
                            "Delete account",
                            selected_username,
                            "Failure",
                            str(error),
                        )
                    else:
                        st.success("Local account deleted.")
                        _audit_account_action(
                            "Delete account",
                            selected_username,
                        )
                        st.rerun()

    with tabs[1]:
        try:
            events = get_audit_events()
        except (OSError, sqlite3.Error, ValueError) as error:
            st.error(f"Could not load the audit log: {error}")
            return

        if not events:
            st.info("No audit events have been recorded.")
            return

        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Event": event["event_id"],
                        "UTC time": event["occurred_at"],
                        "Username": event["username"],
                        "Role": event["role"],
                        "Action": event["action"],
                        "Target": event["target"],
                        "Outcome": event["outcome"],
                        "Details": event["details"],
                    }
                    for event in events
                ]
            ),
            hide_index=True,
            width="stretch",
        )


render_administration()
