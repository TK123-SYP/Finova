"""Finova customer registration and directory."""

import sqlite3

import pandas as pd
import streamlit as st

from database.customer_db import (
    CUSTOMER_CATEGORIES,
    CUSTOMER_STATUSES,
    create_customer,
    delete_customer,
    get_customers,
    update_customer,
    validate_customer,
)
from utils.auth import has_role
from utils.helpers import render_welcome_banner


def render_customer_management() -> None:
    can_write = has_role("Analyst", "Admin")
    can_delete = has_role("Admin")

    try:
        customers = get_customers()
    except sqlite3.Error as error:
        st.error(f"Could not load customer records: {error}")
        return

    render_welcome_banner(
        "Customer Management",
        "Register, find, update and manage customer profiles securely.",
    )
    st.markdown(
        '<div class="section-heading">Customer directory</div>',
        unsafe_allow_html=True,
    )
    st.caption(f"{len(customers):,} customer profile(s) stored in Finova.")
    if not can_write:
        st.caption("Viewer access: customer records are read-only.")

    tab_names = ["▤ Customer directory"]
    if can_write:
        tab_names.insert(0, "＋ Register customer")
    tabs = st.tabs(tab_names)
    directory_tab = tabs[-1]

    if can_write:
        with tabs[0]:
            with st.form("register_customer_form", clear_on_submit=True):
                name_col, email_col = st.columns(2)
                full_name = name_col.text_input("Full name", max_chars=100)
                email = email_col.text_input("Email address", max_chars=254)
                phone_col, category_col, status_col = st.columns(3)
                phone = phone_col.text_input("Phone (optional)", max_chars=20)
                category = category_col.selectbox("Category", CUSTOMER_CATEGORIES)
                status = status_col.selectbox("Status", CUSTOMER_STATUSES)
                register_submitted = st.form_submit_button(
                    "Register customer", type="primary", width="stretch"
                )
            if register_submitted:
                customer, validation_error = validate_customer(
                    full_name, email, phone, category, status
                )
                if validation_error:
                    st.error(validation_error)
                else:
                    try:
                        customer_id = create_customer(customer)
                    except sqlite3.IntegrityError:
                        st.error("A customer with this email address is already registered.")
                    except sqlite3.Error as error:
                        st.error(f"Could not register customer: {error}")
                    else:
                        st.success(f"Customer registered successfully. ID: {customer_id}")
                        st.rerun()

    with directory_tab:
        search_col, category_filter_col, status_filter_col = st.columns([2, 1, 1])
        search = search_col.text_input(
            "Search by name or customer ID", placeholder="e.g. Alex or FIN-..."
        )
        category_filter = category_filter_col.selectbox(
            "Category filter", ("All",) + CUSTOMER_CATEGORIES
        )
        status_filter = status_filter_col.selectbox(
            "Status filter", ("All",) + CUSTOMER_STATUSES
        )
        try:
            filtered_customers = get_customers(search, category_filter, status_filter)
        except sqlite3.Error as error:
            st.error(f"Could not search customer records: {error}")
            return

        if not filtered_customers:
            st.info("No customers match these filters.")
            return

        table_rows = [
            {
                "Customer ID": customer["customer_id"],
                "Name": customer["full_name"],
                "Email": customer["email"],
                "Phone": customer["phone"] or "-",
                "Category": customer["category"],
                "Status": customer["status"],
                "Registered": customer["created_at"][:10],
            }
            for customer in filtered_customers
        ]
        st.dataframe(
            pd.DataFrame(table_rows),
            hide_index=True,
            width="stretch",
            column_config={
                "Customer ID": st.column_config.TextColumn("Customer ID", width="small"),
                "Name": st.column_config.TextColumn("Name", width="medium"),
                "Email": st.column_config.TextColumn("Email", width="medium"),
            },
        )

        customer_options = [customer["customer_id"] for customer in filtered_customers]
        customer_by_id = {
            customer["customer_id"]: customer for customer in filtered_customers
        }
        selected_customer_id = st.selectbox(
            "Select a customer",
            customer_options,
            format_func=lambda customer_id: (
                f"{customer_by_id[customer_id]['full_name']} ({customer_id})"
            ),
        )
        selected_customer = customer_by_id[selected_customer_id]

        if can_write:
            with st.expander("Edit customer profile", expanded=False):
                with st.form(f"edit_customer_{selected_customer_id}"):
                    edit_name_col, edit_email_col = st.columns(2)
                    edited_name = edit_name_col.text_input(
                        "Full name",
                        value=selected_customer["full_name"],
                        max_chars=100,
                    )
                    edited_email = edit_email_col.text_input(
                        "Email address",
                        value=selected_customer["email"],
                        max_chars=254,
                    )
                    edit_phone_col, edit_category_col, edit_status_col = st.columns(3)
                    edited_phone = edit_phone_col.text_input(
                        "Phone (optional)",
                        value=selected_customer["phone"],
                        max_chars=20,
                    )
                    edited_category = edit_category_col.selectbox(
                        "Category",
                        CUSTOMER_CATEGORIES,
                        index=CUSTOMER_CATEGORIES.index(selected_customer["category"]),
                    )
                    edited_status = edit_status_col.selectbox(
                        "Status",
                        CUSTOMER_STATUSES,
                        index=CUSTOMER_STATUSES.index(selected_customer["status"]),
                    )
                    edit_submitted = st.form_submit_button(
                        "Save changes", type="primary"
                    )
                if edit_submitted:
                    updated_customer, validation_error = validate_customer(
                        edited_name,
                        edited_email,
                        edited_phone,
                        edited_category,
                        edited_status,
                    )
                    if validation_error:
                        st.error(validation_error)
                    else:
                        try:
                            update_customer(selected_customer_id, updated_customer)
                        except sqlite3.IntegrityError:
                            st.error("Another customer is already using this email address.")
                        except sqlite3.Error as error:
                            st.error(f"Could not update customer: {error}")
                        else:
                            st.success("Customer profile updated.")
                            st.rerun()

        if can_delete:
            with st.expander("Delete customer", expanded=False):
                st.warning(
                    f"Delete {selected_customer['full_name']} "
                    f"({selected_customer_id})? This cannot be undone."
                )
                confirm_delete = st.checkbox(
                    "I confirm that I want to permanently delete this customer."
                )
                if st.button(
                    "Delete customer",
                    type="secondary",
                    disabled=not confirm_delete,
                ):
                    try:
                        delete_customer(selected_customer_id)
                    except sqlite3.IntegrityError:
                        st.error(
                            "This customer has linked transaction history "
                            "and cannot be deleted."
                        )
                    except sqlite3.Error as error:
                        st.error(f"Could not delete customer: {error}")
                    else:
                        st.success("Customer deleted.")
                        st.rerun()


render_customer_management()
