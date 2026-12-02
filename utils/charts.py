"""Reusable Plotly charts for Finova analytics pages."""

from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go


def monthly_transaction_figure() -> go.Figure:
    """Build the existing illustrative monthly transaction trend."""
    month_starts = pd.date_range(
        end=pd.Timestamp.now().to_period("M").to_timestamp(), periods=12, freq="MS"
    )
    monthly_data = pd.DataFrame(
        {
            "Month": month_starts,
            "Transactions": [184, 197, 205, 191, 224, 238, 231, 259, 247, 276, 291, 308],
        }
    )
    figure = px.line(
        monthly_data,
        x="Month",
        y="Transactions",
        markers=True,
        color_discrete_sequence=["#315BCE"],
        labels={"Month": "Month", "Transactions": "Transaction count"},
    )
    figure.update_layout(
        margin=dict(l=8, r=8, t=12, b=8),
        plot_bgcolor="white",
        paper_bgcolor="white",
        hovermode="x unified",
    )
    return figure


def customer_segments_figure(
    customers: list[dict[str, Any]],
) -> tuple[go.Figure, str]:
    """Build a segment chart from real registered profiles or labelled sample data."""
    if customers:
        counts: dict[str, int] = {}
        for customer in customers:
            category = str(customer["category"])
            counts[category] = counts.get(category, 0) + 1
        segment_data = pd.DataFrame(
            [
                {"Segment": category, "Customers": count}
                for category, count in counts.items()
            ]
        )
        caption = "Customer segments are calculated from registered records."
    else:
        segment_data = pd.DataFrame(
            {"Segment": ["Retail", "Premium", "Business"], "Customers": [58, 27, 15]}
        )
        caption = "Illustrative sample segmentation - no customers are registered yet."

    figure = px.pie(
        segment_data,
        names="Segment",
        values="Customers",
        hole=0.62,
        color_discrete_sequence=["#315BCE", "#8B5CF6", "#0D9488"],
    )
    figure.update_traces(
        textinfo="label+percent",
        hovertemplate="%{label}: %{value}<extra></extra>",
    )
    figure.update_layout(
        margin=dict(l=8, r=8, t=12, b=8),
        paper_bgcolor="white",
        showlegend=True,
        legend_title_text="Segment",
    )
    return figure, caption


def transaction_distribution_figure() -> go.Figure:
    """Build the existing illustrative transaction channel distribution."""
    transaction_data = pd.DataFrame(
        {
            "Channel": ["Card", "Transfers", "Direct debit", "Cash"],
            "Transactions": [412, 286, 173, 94],
        }
    )
    figure = px.bar(
        transaction_data,
        x="Channel",
        y="Transactions",
        color="Channel",
        color_discrete_sequence=["#315BCE", "#8B5CF6", "#0D9488", "#64748B"],
        labels={"Transactions": "Transaction count"},
    )
    figure.update_layout(
        showlegend=False,
        margin=dict(l=8, r=8, t=12, b=8),
        plot_bgcolor="white",
        paper_bgcolor="white",
    )
    return figure


def transaction_trend_figure(monthly_counts: list[dict[str, Any]]) -> go.Figure:
    """Build a monthly transaction-count trend from database aggregates."""
    data = pd.DataFrame(monthly_counts).rename(
        columns={"month": "Month", "transaction_count": "Transactions"}
    )
    figure = px.line(
        data,
        x="Month",
        y="Transactions",
        markers=True,
        color_discrete_sequence=["#315BCE"],
        labels={"Month": "Month (UTC)", "Transactions": "Transaction count"},
    )
    figure.update_layout(
        margin=dict(l=8, r=8, t=12, b=8),
        plot_bgcolor="white",
        paper_bgcolor="white",
        hovermode="x unified",
    )
    return figure


def transaction_type_figure(type_counts: list[dict[str, Any]]) -> go.Figure:
    """Build a transaction-type distribution from database aggregates."""
    data = pd.DataFrame(type_counts).rename(
        columns={
            "transaction_type": "Transaction type",
            "transaction_count": "Transactions",
        }
    )
    figure = px.bar(
        data,
        x="Transaction type",
        y="Transactions",
        color="Transaction type",
        color_discrete_sequence=["#315BCE", "#8B5CF6", "#0D9488", "#64748B"],
        labels={"Transactions": "Transaction count"},
    )
    figure.update_layout(
        showlegend=False,
        margin=dict(l=8, r=8, t=12, b=8),
        plot_bgcolor="white",
        paper_bgcolor="white",
    )
    return figure


def customer_cluster_scatter_figure(
    assignments: pd.DataFrame,
) -> go.Figure:
    """Plot transaction frequency against recency without exposing customer IDs."""
    data = assignments[["cluster", "transaction_count", "recency_days"]].copy()
    data["cluster_label"] = data["cluster"].map(lambda value: f"Cluster {value}")
    figure = px.scatter(
        data,
        x="transaction_count",
        y="recency_days",
        color="cluster_label",
        color_discrete_sequence=[
            "#315BCE",
            "#8B5CF6",
            "#0D9488",
            "#D97706",
            "#DB2777",
            "#0891B2",
            "#65A30D",
            "#64748B",
        ],
        hover_data={
            "cluster_label": True,
            "transaction_count": True,
            "recency_days": ":.1f",
        },
        labels={
            "cluster_label": "Customer segment",
            "transaction_count": "Completed transactions",
            "recency_days": "Days since last completed transaction",
        },
    )
    figure.update_layout(
        margin=dict(l=8, r=8, t=12, b=8),
        plot_bgcolor="white",
        paper_bgcolor="white",
        legend_title_text="Segment",
    )
    return figure


def customer_cluster_size_figure(cluster_summary: pd.DataFrame) -> go.Figure:
    """Show the number of customers assigned to each cluster."""
    data = cluster_summary.copy()
    data["cluster_label"] = data["cluster"].map(lambda value: f"Cluster {value}")
    figure = px.bar(
        data,
        x="cluster_label",
        y="customers",
        color="cluster_label",
        color_discrete_sequence=[
            "#315BCE",
            "#8B5CF6",
            "#0D9488",
            "#D97706",
            "#DB2777",
            "#0891B2",
            "#65A30D",
            "#64748B",
        ],
        labels={
            "cluster_label": "Customer segment",
            "customers": "Customer count",
        },
    )
    figure.update_traces(texttemplate="%{y}", textposition="outside")
    figure.update_layout(
        showlegend=False,
        margin=dict(l=8, r=8, t=12, b=8),
        plot_bgcolor="white",
        paper_bgcolor="white",
    )
    return figure
