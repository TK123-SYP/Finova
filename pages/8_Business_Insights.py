"""Database-grounded operational business insights."""

import logging
import sqlite3

import pandas as pd
import plotly.express as px
import streamlit as st

from database.transaction_db import get_business_insight_activity
from utils.helpers import render_welcome_banner


logger = logging.getLogger(__name__)


def render_business_insights() -> None:
    render_welcome_banner(
        "Business Insights",
        "Operational summaries grounded in recorded transaction activity.",
    )
    st.caption(
        "Counts describe transactions only. Currency amounts are not combined across "
        "currencies and no values are presented as profit or revenue."
    )
    try:
        activity = get_business_insight_activity()
    except (OSError, sqlite3.Error):
        logger.exception("Could not load business insight aggregates.")
        st.error("Business insight data could not be loaded.")
        return

    summary = activity["summary"]
    metrics = st.columns(5)
    labels = (
        ("Transactions", "transaction_count"),
        ("Completed", "completed_count"),
        ("Pending", "pending_count"),
        ("Failed", "failed_count"),
        ("Reversed", "reversed_count"),
    )
    for column, (label, key) in zip(metrics, labels):
        column.metric(label, f"{summary[key]:,}")

    chart_columns = st.columns(2)
    with chart_columns[0]:
        st.subheader("Transaction status")
        status_frame = pd.DataFrame(activity["status_counts"]).rename(
            columns={"status": "Status", "transaction_count": "Transactions"}
        )
        if not status_frame.empty:
            figure = px.bar(
                status_frame,
                x="Status",
                y="Transactions",
                color="Status",
            )
            st.plotly_chart(figure, width="stretch")
        else:
            st.info("No transaction status data is available.")

    with chart_columns[1]:
        st.subheader("Currency distribution")
        currency_frame = pd.DataFrame(activity["currency_counts"]).rename(
            columns={"currency": "Currency", "transaction_count": "Transactions"}
        )
        if not currency_frame.empty:
            figure = px.bar(
                currency_frame,
                x="Currency",
                y="Transactions",
                color="Currency",
            )
            st.plotly_chart(figure, width="stretch")
        else:
            st.info("No currency data is available.")

    st.subheader("Monthly transaction activity")
    monthly_frame = pd.DataFrame(activity["monthly_counts"]).rename(
        columns={"month": "Month", "transaction_count": "Transactions"}
    )
    if not monthly_frame.empty:
        figure = px.line(
            monthly_frame,
            x="Month",
            y="Transactions",
            markers=True,
        )
        st.plotly_chart(figure, width="stretch")
    else:
        st.info("No monthly transaction data is available.")

    with st.expander("Transaction type distribution"):
        type_frame = pd.DataFrame(activity["type_counts"]).rename(
            columns={"transaction_type": "Transaction type", "transaction_count": "Transactions"}
        )
        if not type_frame.empty:
            st.dataframe(type_frame, hide_index=True, width="stretch")
        else:
            st.info("No transaction type data is available.")


render_business_insights()