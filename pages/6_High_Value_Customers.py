"""Transparent high-value customer ranking page."""

import logging
import sqlite3

import pandas as pd
import streamlit as st

from database.customer_db import get_customer_profile_activity
from models.high_value_model import identify_high_value_customers
from utils.helpers import render_welcome_banner


logger = logging.getLogger(__name__)


def render_high_value_customers() -> None:
    render_welcome_banner(
        "High-Value Customers",
        "Review exploratory customer-value signals without cross-currency totals.",
    )
    st.info(
        "This ranking uses completed transaction counts, recency, category, and profile "
        "status. It is not a profitability or creditworthiness determination."
    )
    try:
        rows = get_customer_profile_activity()
        customers = identify_high_value_customers(rows)
    except (OSError, sqlite3.Error):
        logger.exception("Could not load high-value customer activity.")
        st.error("High-value customer activity could not be loaded.")
        return
    except ValueError:
        logger.exception("High-value customer data failed validation.")
        st.error("High-value customer signals could not be prepared safely.")
        return

    if not customers:
        st.info("Register a customer before reviewing high-value signals.")
        return

    high_count = sum(customer.tier == "High" for customer in customers)
    medium_count = sum(customer.tier == "Medium" for customer in customers)
    low_count = sum(customer.tier == "Low" for customer in customers)
    columns = st.columns(4)
    columns[0].metric("Customers ranked", len(customers))
    columns[1].metric("High tier", high_count)
    columns[2].metric("Medium tier", medium_count)
    columns[3].metric("Low tier", low_count)

    frame = pd.DataFrame(
        [
            {
                "Customer ID": customer.customer_id,
                "Value score": customer.score,
                "Tier": customer.tier,
                "Completed transactions": customer.completed_transactions,
                "Category": customer.category,
                "Status": customer.status,
                "Days since last activity": (
                    customer.recency_days
                    if customer.recency_days is not None
                    else -1
                ),
                "Factors": "; ".join(customer.factors),
            }
            for customer in customers
        ]
    )
    st.caption("In the recency column, -1 means no recorded transaction history.")
    st.dataframe(frame, hide_index=True, width="stretch", height=420)


render_high_value_customers()