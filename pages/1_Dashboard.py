"""Finova executive dashboard."""

import sqlite3
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from database.customer_db import get_customers
from utils.charts import (
    customer_segments_figure,
    monthly_transaction_figure,
    transaction_distribution_figure,
)
from utils.helpers import render_welcome_banner
from utils.styling import render_finova_logo


def render_dashboard() -> None:
    try:
        customers = get_customers()
    except sqlite3.Error as error:
        st.error(f"Could not load customer analytics: {error}")
        return

    total_customers = len(customers)
    active_customers = sum(customer["status"] == "Active" for customer in customers)
    at_risk_customers = sum(customer["status"] == "At Risk" for customer in customers)
    high_value_customers = sum(
        customer["category"] in ("Premium", "Business") for customer in customers
    )

    logo_column, welcome_column = st.columns([1, 4])
    with logo_column:
        render_finova_logo(width=180)
    with welcome_column:
        render_welcome_banner(
            "Welcome to Finova 👋",
            "Customer intelligence and business analytics, grounded in your registered customer records.",
        )
    st.markdown(
        '<div class="section-heading">Executive Overview</div>',
        unsafe_allow_html=True,
    )
    st.caption("Live customer metrics reflect records saved in Finova's local SQLite database.")

    kpi_columns = st.columns(4)
    kpis = (
        ("👥 Total Customers", total_customers, "Registered profiles", "blue-card"),
        ("✅ Active Customers", active_customers, "Currently active", "teal-card"),
        ("⚠️ At-Risk Customers", at_risk_customers, "Marked for attention", "purple-card"),
        ("💎 Premium & Business", high_value_customers, "Higher-value segments", "navy-card"),
    )
    for column, (label, value, detail, card_class) in zip(kpi_columns, kpis):
        with column:
            st.markdown(
                f"""
                <div class="metric-card {card_class}">
                    <h3>{label}</h3>
                    <h2>{value:,}</h2>
                    <p>{detail}</p>
                </div>
                """,
                unsafe_allow_html=True,
            )

    st.markdown(
        '<div class="section-heading">Business Analytics</div>',
        unsafe_allow_html=True,
    )
    left_chart, right_chart = st.columns(2)
    with left_chart:
        st.markdown('<div class="analytics-card">', unsafe_allow_html=True)
        st.markdown("#### Monthly transaction trend")
        st.caption("Illustrative sample transaction counts - not live banking activity.")
        st.plotly_chart(
            monthly_transaction_figure(), width="stretch", key="monthly_trend"
        )
        st.markdown("</div>", unsafe_allow_html=True)

    segments, segment_caption = customer_segments_figure(customers)
    with right_chart:
        st.markdown('<div class="analytics-card">', unsafe_allow_html=True)
        st.markdown("#### Customer segmentation")
        st.caption(segment_caption)
        st.plotly_chart(segments, width="stretch", key="customer_segments")
        st.markdown("</div>", unsafe_allow_html=True)

    lower_left, lower_right = st.columns([1.2, 0.8])
    with lower_left:
        st.markdown('<div class="analytics-card">', unsafe_allow_html=True)
        st.markdown("#### Transaction distribution")
        st.caption("Illustrative sample counts by channel - not live banking activity.")
        st.plotly_chart(
            transaction_distribution_figure(),
            width="stretch",
            key="transaction_distribution",
        )
        st.markdown("</div>", unsafe_allow_html=True)

    with lower_right:
        st.markdown('<div class="analytics-card">', unsafe_allow_html=True)
        st.markdown("#### Customer activity")
        st.metric("Active profiles", f"{active_customers:,}")
        current_month = datetime.now(timezone.utc).strftime("%Y-%m")
        st.metric(
            "Registered this month",
            sum(customer["created_at"][:7] == current_month for customer in customers),
        )
        recent_customers = customers[:5]
        if recent_customers:
            st.caption("Recently registered")
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Customer": customer["full_name"],
                            "Category": customer["category"],
                            "Status": customer["status"],
                        }
                        for customer in recent_customers
                    ]
                ),
                hide_index=True,
                width="stretch",
            )
        else:
            st.info("No customer activity yet. Register a customer to populate live summaries.")
        st.markdown("</div>", unsafe_allow_html=True)


render_dashboard()