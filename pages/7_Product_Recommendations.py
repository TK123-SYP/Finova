"""Explainable product suggestion page."""

import logging
import sqlite3

import streamlit as st

from database.transaction_db import (
    get_customer_recommendation_activity,
    get_recommendation_customer_ids,
)
from models.recommendation_model import (
    MAXIMUM_MINIMUM_TRANSACTIONS,
    MAX_RECOMMENDATIONS,
    MINIMUM_ELIGIBLE_TRANSACTIONS,
    generate_product_recommendations,
)
from utils.helpers import render_welcome_banner


logger = logging.getLogger(__name__)


def render_product_recommendations() -> None:
    render_welcome_banner(
        "Product Recommendations",
        "Explore optional banking services suggested from completed activity.",
    )
    st.info(
        "These are transparent, rule-based suggestions for exploration only. "
        "They are not financial advice, eligibility decisions, or automatic loan approvals."
    )

    try:
        customer_ids = get_recommendation_customer_ids()
    except (OSError, sqlite3.Error):
        logger.exception("Could not load recommendation customer options.")
        st.error("Customer options could not be loaded. Please try again later.")
        return

    if not customer_ids:
        st.info("Register a customer before viewing activity-based suggestions.")
        return

    selected_customer_id = st.selectbox("Customer ID", customer_ids)
    controls = st.columns(2)
    with controls[0]:
        minimum_transactions = st.number_input(
            "Minimum completed history",
            min_value=1,
            max_value=MAXIMUM_MINIMUM_TRANSACTIONS,
            value=MINIMUM_ELIGIBLE_TRANSACTIONS,
            step=1,
            help="Customers with less completed history receive no suggestions.",
        )
    with controls[1]:
        maximum_recommendations = st.slider(
            "Maximum suggestions",
            min_value=1,
            max_value=MAX_RECOMMENDATIONS,
            value=3,
        )

    try:
        activity_rows = get_customer_recommendation_activity(selected_customer_id)
    except ValueError as error:
        st.warning(str(error))
        return
    except (OSError, sqlite3.Error):
        logger.exception("Could not load customer recommendation activity.")
        st.error("Completed transaction activity could not be loaded.")
        return

    if not activity_rows:
        st.warning(
            "This customer is no longer available. Refresh the page and select "
            "a registered customer."
        )
        return

    try:
        result = generate_product_recommendations(
            activity_rows,
            minimum_transactions=int(minimum_transactions),
            maximum_recommendations=int(maximum_recommendations),
        )
    except ValueError:
        logger.exception("Recommendation activity failed validation.")
        st.error("Suggestions could not be prepared from the available activity.")
        return

    metric_columns = st.columns(2)
    metric_columns[0].metric(
        "Completed transactions",
        result.completed_transaction_count,
    )
    metric_columns[1].metric(
        "Minimum history",
        result.minimum_transactions,
    )

    activity_summary = [
        {
            "Transaction type": row["transaction_type"],
            "Completed transactions": row["transaction_count"],
        }
        for row in activity_rows
        if row["transaction_type"] and row["transaction_count"]
    ]
    with st.expander("Activity signals used"):
        if activity_summary:
            st.dataframe(
                activity_summary,
                hide_index=True,
                width="stretch",
            )
        else:
            st.caption("No completed transaction activity is recorded.")

    if not result.eligible:
        st.warning(
            f"Not enough completed transaction history for suggestions. "
            f"This customer has {result.completed_transaction_count}; "
            f"at least {result.minimum_transactions} are required."
        )
        return

    if not result.suggestions:
        st.info(
            "There are no suggestions for the selected activity signals. "
            "No product recommendation has been forced."
        )
        return

    st.subheader("Suggested services")
    st.caption(
        "Suggestions use transaction counts only. Transaction amounts and currencies "
        "are not used to infer affordability or financial suitability."
    )
    suggestion_columns = st.columns(min(3, len(result.suggestions)))
    for index, suggestion in enumerate(result.suggestions):
        with suggestion_columns[index % len(suggestion_columns)]:
            st.markdown(f"#### {suggestion.product_name}")
            st.write(suggestion.rationale)
            st.caption(
                f"Observed signal: {suggestion.activity_count} completed transactions."
            )


render_product_recommendations()
