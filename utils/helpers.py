"""Shared Streamlit page helpers."""

from html import escape

import streamlit as st


def render_welcome_banner(title: str, subtitle: str) -> None:
    """Render the common gradient page heading."""
    st.markdown(
        f"""
        <div class="welcome-banner">
            <h1>{escape(title)}</h1>
            <p>{escape(subtitle)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_placeholder_page(title: str, description: str) -> None:
    """Show an honest placeholder without implying that a feature is implemented."""
    render_welcome_banner(title, description)
    st.info("This page is reserved in Finova's architecture; its feature logic is not implemented yet.")


def render_about_page() -> None:
    """Render Finova's existing About content."""
    render_welcome_banner("About Finova 🏦", "Intelligent Banking. Smarter Decisions.")
    st.markdown("### Our Mission")
    st.write(
        "Finova is an AI-powered financial intelligence platform designed to help "
        "financial institutions understand customer behaviour and make informed "
        "business decisions."
    )
    st.markdown("### Core Capabilities")
    st.markdown(
        """
        - Customer transaction analysis
        - Customer churn prediction
        - Customer segmentation
        - High-value customer identification
        - Banking product recommendations
        - Business intelligence dashboards
        """
    )
    st.info(
        "Finova combines data analytics, machine learning and visualisation to "
        "support better banking decisions."
    )