"""Transaction entry, filtering, and business analytics."""

import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pandas as pd
import streamlit as st

from database.customer_db import get_customers
from database.transaction_db import (
    CURRENCY_MINOR_UNITS,
    TRANSACTION_STATUSES,
    TRANSACTION_TYPES,
    TransactionFilters,
    create_transaction,
    get_monthly_transaction_counts,
    get_transaction_summary,
    get_transaction_type_counts,
    get_transactions,
    validate_transaction,
)
from utils.charts import transaction_trend_figure, transaction_type_figure
from utils.auth import has_role
from utils.helpers import render_welcome_banner


CURRENCY_NAMES = {
    "USD": "US Dollar",
    "EUR": "Euro",
    "GBP": "British Pound",
    "CAD": "Canadian Dollar",
    "AUD": "Australian Dollar",
    "JPY": "Japanese Yen",
    "KWD": "Kuwaiti Dinar",
}


def _format_amount(amount_minor_units: int, currency: str) -> str:
    scale = CURRENCY_MINOR_UNITS[currency]
    amount = Decimal(amount_minor_units).scaleb(-scale)
    return f"{currency} {amount:.{scale}f}"


def _format_transaction_date(value: str) -> str:
    transaction_date = datetime.fromisoformat(value).astimezone(timezone.utc)
    return transaction_date.strftime("%Y-%m-%d %H:%M UTC")


def _render_registration_form(customers: list[dict[str, Any]]) -> None:
    if not customers:
        st.info("Register a customer before adding a transaction.")
        return

    customer_by_id = {customer["customer_id"]: customer for customer in customers}
    now = datetime.now(timezone.utc)
    with st.form("register_transaction_form", clear_on_submit=True):
        customer_id = st.selectbox(
            "Customer",
            list(customer_by_id),
            format_func=lambda value: (
                f"{customer_by_id[value]['full_name']} ({value})"
            ),
        )
        type_col, amount_col, currency_col = st.columns(3)
        transaction_type = type_col.selectbox(
            "Transaction type", TRANSACTION_TYPES
        )
        amount = amount_col.text_input(
            "Amount",
            placeholder="e.g. 125.75",
            help="Enter a positive amount using the selected currency's minor-unit precision.",
            max_chars=24,
        )
        currency = currency_col.selectbox(
            "Currency",
            tuple(CURRENCY_MINOR_UNITS),
            format_func=lambda value: f"{value} - {CURRENCY_NAMES[value]}",
        )
        date_col, time_col, status_col = st.columns(3)
        transaction_day = date_col.date_input("Transaction date (UTC)", value=now.date())
        transaction_time = time_col.time_input(
            "Transaction time (UTC)", value=now.time().replace(microsecond=0)
        )
        status = status_col.selectbox("Status", TRANSACTION_STATUSES, index=1)
        description = st.text_area(
            "Description (optional)", max_chars=500, height=90
        )
        submitted = st.form_submit_button(
            "Save transaction", type="primary", width="stretch"
        )

    if not submitted:
        return

    transaction_datetime = datetime.combine(
        transaction_day, transaction_time, tzinfo=timezone.utc
    )
    transaction, validation_error = validate_transaction(
        customer_id,
        transaction_type,
        amount,
        currency,
        transaction_datetime,
        description,
        status,
    )
    if validation_error:
        st.error(validation_error)
        return

    try:
        transaction_id = create_transaction(transaction)
    except sqlite3.IntegrityError:
        st.error(
            "The transaction could not be saved. Confirm that the selected customer "
            "still exists and the transaction meets the database constraints."
        )
    except sqlite3.Error as error:
        st.error(f"Could not save transaction: {error}")
    else:
        st.success(f"Transaction saved successfully. ID: {transaction_id}")
        st.rerun()


def _render_analytics(customers: list[dict[str, Any]]) -> None:
    today = datetime.now(timezone.utc).date()
    customer_options = ["All customers"] + [
        customer["customer_id"] for customer in customers
    ]
    customer_by_id = {customer["customer_id"]: customer for customer in customers}
    filter_columns = st.columns(5)
    selected_customer = filter_columns[0].selectbox(
        "Customer filter",
        customer_options,
        format_func=lambda value: (
            value
            if value == "All customers"
            else f"{customer_by_id[value]['full_name']} ({value})"
        ),
    )
    selected_type = filter_columns[1].selectbox(
        "Type filter", ("All types",) + TRANSACTION_TYPES
    )
    selected_status = filter_columns[2].selectbox(
        "Status filter", ("All statuses",) + TRANSACTION_STATUSES
    )
    start_date = filter_columns[3].date_input(
        "From (UTC)", value=today - timedelta(days=29)
    )
    end_date = filter_columns[4].date_input("To (UTC)", value=today)

    if start_date > end_date:
        st.error("The start date must be on or before the end date.")
        return

    filters = TransactionFilters(
        customer_id=None if selected_customer == "All customers" else selected_customer,
        transaction_type=None if selected_type == "All types" else selected_type,
        status=None if selected_status == "All statuses" else selected_status,
        start_date=start_date,
        end_date=end_date,
    )
    try:
        summary = get_transaction_summary(filters)
        monthly_counts = get_monthly_transaction_counts(filters)
        type_counts = get_transaction_type_counts(filters)
        transactions = get_transactions(filters)
    except (sqlite3.Error, ValueError) as error:
        st.error(f"Could not load transaction analytics: {error}")
        return

    metrics = st.columns(4)
    for column, label, value in zip(
        metrics,
        ("Transactions", "Completed", "Pending", "Customers"),
        (
            summary["total_transactions"],
            summary["completed_transactions"],
            summary["pending_transactions"],
            summary["unique_customers"],
        ),
    ):
        column.metric(label, f"{value:,}")

    chart_columns = st.columns(2)
    with chart_columns[0]:
        st.markdown("#### Monthly transaction trend")
        if monthly_counts:
            st.plotly_chart(
                transaction_trend_figure(monthly_counts),
                width="stretch",
                key="real_transaction_trend",
            )
        else:
            st.info("No transactions match this date range and filter selection.")
    with chart_columns[1]:
        st.markdown("#### Transaction type distribution")
        if type_counts:
            st.plotly_chart(
                transaction_type_figure(type_counts),
                width="stretch",
                key="real_transaction_type_distribution",
            )
        else:
            st.info("Transaction type analytics will appear when matching records exist.")

    st.markdown("#### Transaction records")
    if not transactions:
        st.info("No transaction records match the selected filters.")
        return

    table_data = [
        {
            "Transaction ID": transaction["transaction_id"],
            "Customer": transaction["customer_name"],
            "Customer ID": transaction["customer_id"],
            "Type": transaction["transaction_type"],
            "Amount": _format_amount(
                transaction["amount_minor_units"], transaction["currency"]
            ),
            "Date (UTC)": _format_transaction_date(transaction["transaction_date"]),
            "Description": transaction["description"] or "-",
            "Status": transaction["status"],
        }
        for transaction in transactions
    ]
    st.dataframe(
        pd.DataFrame(table_data),
        hide_index=True,
        width="stretch",
    )


def render_transaction_analytics() -> None:
    render_welcome_banner(
        "Transaction Analytics",
        "Record, review, and explore customer transaction activity.",
    )
    try:
        customers = get_customers()
    except sqlite3.Error as error:
        st.error(f"Could not load customers for transaction management: {error}")
        return

    can_write = has_role("Analyst", "Admin")
    tab_names = ["📊 Analytics & records"]
    if can_write:
        tab_names.insert(0, "＋ Add transaction")
    tabs = st.tabs(tab_names)
    if can_write:
        with tabs[0]:
            _render_registration_form(customers)
        with tabs[1]:
            _render_analytics(customers)
    else:
        st.caption("Viewer access: transaction records are read-only.")
        with tabs[0]:
            _render_analytics(customers)


render_transaction_analytics()