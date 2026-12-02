"""Explainable churn-risk prototype page."""

import logging
import sqlite3

import pandas as pd
import streamlit as st

from database.transaction_db import get_customer_churn_activity
from models.churn_model import assess_customer_churn
from utils.helpers import render_welcome_banner


logger = logging.getLogger(__name__)


def render_churn_prediction() -> None:
    render_welcome_banner(
        "Churn Prediction",
        "Review transparent, rule-based churn-risk signals.",
    )
    st.info(
        "This prototype scores churn risk from transaction recency and activity patterns. "
        "It is exploratory and does not use trained outcomes or guarantee predictions."
    )

    try:
        activity_rows = get_customer_churn_activity()
        assessment = assess_customer_churn(activity_rows)
    except (OSError, sqlite3.Error):
        logger.exception("Could not load churn activity.")
        st.error("Customer churn signals could not be loaded. Please try again later.")
        return
    except ValueError:
        logger.exception("Churn activity failed validation.")
        st.error("Customer churn signals could not be prepared safely.")
        return

    if not assessment.risks:
        st.info("Register a customer before reviewing churn-risk signals.")
        return

    low_count = sum(risk.risk_level == "Low" for risk in assessment.risks)
    medium_count = sum(risk.risk_level == "Medium" for risk in assessment.risks)
    high_count = sum(risk.risk_level == "High" for risk in assessment.risks)
    metric_columns = st.columns(4)
    metric_columns[0].metric("Customers assessed", len(assessment.risks))
    metric_columns[1].metric("Low risk", low_count)
    metric_columns[2].metric("Medium risk", medium_count)
    metric_columns[3].metric("High risk", high_count)

    st.caption(
        f"Risk assessment reference date: {assessment.as_of[:10]} "
        "(based on available UTC transaction dates)."
    )
    st.caption(
        "In the recency column, -1 means no recorded transaction history."
    )

    risk_frame = pd.DataFrame(
        [
            {
                "Customer ID": risk.customer_id,
                "Risk score": risk.risk_score,
                "Risk level": risk.risk_level,
                "Completed transactions": risk.completed_count,
                "Days since last activity": (
                    risk.recency_days if risk.recency_days is not None else -1
                ),
                "Recent 90-day activity": risk.recent_activity_count,
                "Earlier activity": risk.earlier_activity_count,
                "Key factors": "; ".join(risk.factors),
            }
            for risk in assessment.risks
        ]
    )
    st.dataframe(
        risk_frame,
        hide_index=True,
        width="stretch",
        height=420,
    )


render_churn_prediction()