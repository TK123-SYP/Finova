"""Interactive K-Means customer segmentation page."""

import logging
import sqlite3

import streamlit as st

from database.transaction_db import (
    CURRENCY_MINOR_UNITS,
    TRANSACTION_TYPES,
    get_customer_segmentation_activity,
    get_customer_transaction_readiness,
)
from models.segmentation_model import (
    MAX_CLUSTERS,
    build_customer_features,
    fit_customer_segments,
)
from utils.charts import (
    customer_cluster_scatter_figure,
    customer_cluster_size_figure,
)


logger = logging.getLogger(__name__)


def render_customer_segmentation() -> None:
    st.markdown(
        """
        <div class="welcome-banner">
            <h1>Customer Segmentation</h1>
            <p>Explore customer activity patterns with privacy-conscious K-Means clustering.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.caption(
        "Exploratory analysis only. Segments are not credit decisions, profitability "
        "measures, or automatic product approvals."
    )

    try:
        activity_rows = get_customer_segmentation_activity()
        readiness = get_customer_transaction_readiness()
    except (OSError, sqlite3.Error):
        logger.exception("Could not load customer segmentation aggregates.")
        st.error("Customer activity could not be loaded. Please try again later.")
        return

    if not activity_rows:
        st.info("No registered customers are available for segmentation.")
        return

    st.subheader("Transaction data readiness")
    readiness_columns = st.columns(4)
    readiness_columns[0].metric(
        "Registered customers",
        readiness["total_customers"],
    )
    readiness_columns[1].metric(
        "Recorded transactions",
        readiness["total_transactions"],
    )
    readiness_columns[2].metric(
        "Customers with history",
        readiness["customers_with_transactions"],
    )
    readiness_columns[3].metric(
        "Customers without history",
        readiness["customers_without_transactions"],
    )
    first_date = readiness["first_transaction_date"]
    last_date = readiness["last_transaction_date"]
    if first_date and last_date:
        st.caption(
            f"Recorded transaction date range: {first_date[:10]} to {last_date[:10]} "
            "(all transaction statuses)."
        )
    with st.expander("Transaction coverage by currency and type"):
        distribution_columns = st.columns(2)
        with distribution_columns[0]:
            st.markdown("**Currencies**")
            st.dataframe(
                readiness["currency_counts"],
                hide_index=True,
                width="stretch",
            )
        with distribution_columns[1]:
            st.markdown("**Transaction types**")
            st.dataframe(
                readiness["transaction_type_counts"],
                hide_index=True,
                width="stretch",
            )

    transaction_totals: dict[str, int] = {}
    for row in activity_rows:
        customer_id = str(row.get("customer_id") or "")
        transaction_totals[customer_id] = transaction_totals.get(customer_id, 0) + int(
            row.get("transaction_count") or 0
        )
    maximum_history = max(transaction_totals.values(), default=0)
    history_limit = max(1, maximum_history)
    default_history = min(3, history_limit)

    minimum_history = st.number_input(
        "Minimum completed transactions per customer",
        min_value=1,
        max_value=history_limit,
        value=default_history,
        step=1,
        help=(
            "Customers below this completed-transaction threshold are excluded "
            "from clustering."
        ),
    )

    try:
        feature_set = build_customer_features(
            activity_rows,
            CURRENCY_MINOR_UNITS,
            TRANSACTION_TYPES,
            minimum_transactions=int(minimum_history),
        )
    except ValueError:
        logger.exception("Customer segmentation data failed validation.")
        st.error(
            "Customer activity could not be prepared safely. Check the transaction "
            "records and try again."
        )
        return

    metric_columns = st.columns(4)
    metric_columns[0].metric("Registered customers", feature_set.customer_count)
    metric_columns[1].metric("Eligible customers", len(feature_set.features))
    metric_columns[2].metric(
        "Excluded for limited history", feature_set.excluded_customer_count
    )
    metric_columns[3].metric(
        "Reference date",
        feature_set.reference_date[:10],
    )

    st.caption(
        "Only completed transactions are used. Currency totals are kept in separate "
        "features and never combined. Individual customer identifiers and contact "
        "details are not displayed."
    )

    eligible_count = len(feature_set.features)
    if eligible_count < 3:
        st.warning(
            "Not enough eligible customer records for meaningful clustering. "
            "At least 3 customers must meet the selected transaction-history threshold."
        )
        return

    maximum_clusters = min(MAX_CLUSTERS, eligible_count - 1)
    default_clusters = min(4, maximum_clusters)
    cluster_count = st.slider(
        "Number of customer segments",
        min_value=2,
        max_value=maximum_clusters,
        value=default_clusters,
        step=1,
        help="Choose fewer clusters than eligible customers (maximum 8).",
    )

    try:
        result = fit_customer_segments(
            feature_set,
            cluster_count=int(cluster_count),
        )
    except ValueError as error:
        st.warning(str(error))
        return

    summary = result.cluster_summary.rename(
        columns={
            "cluster": "Segment",
            "customers": "Customers",
            "average_transactions": "Avg completed transactions",
            "average_recency_days": "Avg days since last transaction",
        }
    )
    column_config = {}
    for currency, minor_units in CURRENCY_MINOR_UNITS.items():
        source_column = f"average_amount_{currency}"
        if source_column in result.cluster_summary.columns:
            display_column = f"Avg total {currency} per customer"
            summary = summary.rename(columns={source_column: display_column})
            column_config[display_column] = st.column_config.NumberColumn(
                display_column,
                format=f"%.{minor_units}f",
            )

    summary_columns = st.columns([1, 2])
    summary_columns[0].metric(
        "Silhouette score",
        f"{result.silhouette_score:.2f}",
        help=(
            "A relative clustering-quality indicator, not a measure of model "
            "accuracy or business performance."
        ),
    )
    summary_columns[1].metric("Features used", result.feature_count)

    chart_columns = st.columns(2)
    with chart_columns[0]:
        st.plotly_chart(
            customer_cluster_size_figure(result.cluster_summary),
            width="stretch",
        )
    with chart_columns[1]:
        st.plotly_chart(
            customer_cluster_scatter_figure(result.assignments),
            width="stretch",
        )

    st.subheader("Segment activity summary")
    st.dataframe(
        summary,
        column_config=column_config,
        hide_index=True,
        width="stretch",
    )
    st.info(
        "Cluster labels are generated for this analysis and do not imply a customer "
        "ranking. Review the activity summaries before drawing business conclusions."
    )


render_customer_segmentation()
