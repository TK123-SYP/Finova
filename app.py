"""Finova Streamlit entry point and multipage navigation."""

import sqlite3

import streamlit as st

from utils.auth import require_authentication
from utils.styling import (
    apply_shared_styles,
    render_footer,
    render_sidebar_branding,
)


st.set_page_config(
    page_title="Finova | Banking Intelligence",
    page_icon="🏦",
    layout="wide",
    initial_sidebar_state="expanded",
)

apply_shared_styles()
authenticated_user = require_authentication()

render_sidebar_branding()

st.sidebar.caption(
    f"Signed in: {authenticated_user.username} ({authenticated_user.role})"
)
if st.sidebar.button("Sign out"):
    st.session_state.pop("finova_user", None)
    st.rerun()

try:
    from database.initialize_db import initialize_database

    initialize_database()
except (OSError, sqlite3.Error, ValueError) as error:
    st.error(
        "Finova could not initialize its customer database. Check that the "
        "database.path secret (or FINOVA_DATABASE_PATH) points to a writable "
        f"SQLite location: {error}"
    )
    st.stop()

navigation_sections = {
        "Overview": [
            st.Page(
                "pages/1_Dashboard.py",
                title="Dashboard",
                icon="📊",
                default=True,
            ),
            st.Page(
                "pages/8_Business_Insights.py",
                title="Business Insights",
                icon="💡",
            ),
        ],
        "Customers": [
            st.Page(
                "pages/2_Customer_Management.py",
                title="Customer Management",
                icon="👥",
            ),
            st.Page(
                "pages/5_Customer_Segmentation.py",
                title="Customer Segmentation",
                icon="🧩",
            ),
            st.Page(
                "pages/6_High_Value_Customers.py",
                title="High-Value Customers",
                icon="💎",
            ),
        ],
        "Intelligence": [
            st.Page(
                "pages/3_Transaction_Analytics.py",
                title="Transaction Analytics",
                icon="📈",
            ),
            st.Page(
                "pages/4_Churn_Prediction.py",
                title="Churn Prediction",
                icon="⚠️",
            ),
            st.Page(
                "pages/7_Product_Recommendations.py",
                title="Product Recommendations",
                icon="✨",
            ),
        ],
        "About": [
            st.Page(
                "pages/9_About_Finova.py",
                title="About Finova",
                icon="🏦",
            )
        ],
    }
if authenticated_user.role == "Admin":
    navigation_sections["Administration"] = [
            st.Page(
                "pages/10_Administration.py",
                title="Administration",
                icon="🔐",
            )
    ]

navigation = st.navigation(navigation_sections)
navigation.run()
render_footer()
