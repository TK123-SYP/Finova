"""Shared Finova design system and page chrome."""

from pathlib import Path

import streamlit as st


LOGO_PATH = Path(__file__).resolve().parents[1] / "assets" / "finova_logo.png"


def render_finova_logo(width: int) -> None:
    """Render the FINOVA logo when its configured asset is available."""
    if LOGO_PATH.is_file():
        st.image(str(LOGO_PATH), width=width)
    else:
        st.warning("The FINOVA logo is unavailable. Check assets/finova_logo.png.")


def apply_shared_styles() -> None:
    """Apply the Finova palette, typography, and responsive card styles."""
    styles = """
        <style>
        .stApp {
            background: #F4F6FC;
            color: #172554;
            font-family: 'Segoe UI', sans-serif;
        }
        .block-container {
            padding-top: 2rem;
            padding-bottom: 3rem;
        }
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #101B3D, #192B57);
        }
        [data-testid="stSidebar"] * {
            color: #FFFFFF !important;
        }
        [data-testid="stSidebar"] hr {
            border-color: #34466F;
        }
        h1, h2, h3 {
            color: #172554;
            font-weight: 700;
        }
        .welcome-banner {
            background: linear-gradient(120deg, #172554, #315BCE, #7046B8);
            padding: 32px;
            border-radius: 18px;
            color: white;
            margin-bottom: 28px;
            box-shadow: 0 8px 25px rgba(30, 64, 175, 0.18);
        }
        .welcome-banner h1 {
            color: white;
            font-size: 34px;
            margin-bottom: 8px;
        }
        .welcome-banner p {
            color: #E0E7FF;
            font-size: 16px;
            margin-bottom: 0;
        }
        .metric-card {
            padding: 23px;
            border-radius: 16px;
            color: white;
            min-height: 145px;
            box-shadow: 0 6px 18px rgba(15, 23, 42, 0.10);
            transition: transform 0.25s ease, box-shadow 0.25s ease;
        }
        .metric-card:hover {
            transform: translateY(-5px);
            box-shadow: 0 12px 25px rgba(15, 23, 42, 0.16);
        }
        .metric-card h3 {
            color: white;
            font-size: 15px;
            font-weight: 500;
            margin: 0;
        }
        .metric-card h2 {
            color: white;
            font-size: 32px;
            margin: 14px 0 0 0;
        }
        .metric-card p {
            color: #E5E7EB;
            font-size: 13px;
            margin-top: 5px;
        }
        .blue-card {
            background: linear-gradient(135deg, #2563EB, #1D4ED8);
        }
        .purple-card {
            background: linear-gradient(135deg, #8B5CF6, #6D28D9);
        }
        .teal-card {
            background: linear-gradient(135deg, #0D9488, #0F766E);
        }
        .navy-card {
            background: linear-gradient(135deg, #334155, #172554);
        }
        .feature-card, .analytics-card {
            background: white;
            padding: 20px;
            border-radius: 16px;
            border: 1px solid #E5E7EB;
            box-shadow: 0 4px 14px rgba(15, 23, 42, 0.05);
            margin-bottom: 18px;
        }
        .feature-card {
            min-height: 150px;
            transition: transform 0.25s ease, box-shadow 0.25s ease;
        }
        .feature-card:hover {
            transform: translateY(-4px);
            box-shadow: 0 10px 22px rgba(15, 23, 42, 0.10);
        }
        .feature-card h3 {
            color: #1E3A8A;
            font-size: 17px;
        }
        .feature-card p {
            color: #64748B;
            font-size: 14px;
        }
        .section-heading {
            color: #172554;
            font-size: 23px;
            font-weight: 700;
            margin-top: 28px;
            margin-bottom: 15px;
        }
        .footer {
            text-align: center;
            color: #64748B;
            font-size: 13px;
            padding: 25px;
            margin-top: 30px;
        }
        @media (max-width: 768px) {
            .welcome-banner {
                padding: 22px;
            }
            .welcome-banner h1 {
                font-size: 26px;
            }
            .metric-card {
                min-height: 125px;
                padding: 17px;
            }
            .metric-card h2 {
                font-size: 25px;
            }
        }
        </style>
        """
    st.markdown(
        styles,
        unsafe_allow_html=True,
    )


def render_sidebar_branding() -> None:
    """Render the shared Finova identity and application status."""
    with st.sidebar:
        render_finova_logo(width=180)
        st.markdown(
            """
            <hr>
            <div style="padding:10px;">
                <p style="font-size:13px; color:#A5B4FC;">SYSTEM STATUS</p>
                <p>🟢 Application Online</p>
                <p style="font-size:12px; color:#A5B4FC;">Version 1.0.0</p>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_footer() -> None:
    """Render the shared Finova footer."""
    st.markdown(
        """
        <div class="footer">
            FINOVA © 2026 | Intelligent Banking. Smarter Decisions.
        </div>
        """,
        unsafe_allow_html=True,
    )