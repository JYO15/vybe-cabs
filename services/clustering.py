"""
Employee clustering service.

Pipeline:
1. Group employees by shift_time.
2. Within each shift group, cluster employees geographically using KMeans.
3. Ensure no cluster exceeds the maximum vehicle capacity.
"""

import logging
import math
from typing import Dict, List

import pandas as pd
from sklearn.cluster import KMeans
import numpy as np

logger = logging.getLogger(__name__)


def cluster_employees(
    employees_df: pd.DataFrame,
    max_capacity: int = 6,
) -> Dict[str, List[List[dict]]]:
    """
    Cluster employees by shift time and then by geography.

    Args:
        employees_df: DataFrame with columns [id, latitude, longitude, shift_time]
        max_capacity: max employees per cluster (= vehicle capacity)

    Returns:
        Dict keyed by shift_time string.
        Value is a list of clusters; each cluster is a list of employee dicts.

        Example:
        {
          "08:00": [
              [{"id": 1, "latitude": ..., "longitude": ...}, ...],  # cluster 0
              [{"id": 5, ...}, ...],                                 # cluster 1
          ],
          "20:00": [...]
        }
    """
    required_cols = {"id", "latitude", "longitude", "shift_time"}
    missing = required_cols - set(employees_df.columns)
    if missing:
        raise ValueError(f"Employees CSV missing columns: {missing}")

    # Normalise shift_time to string so it's hashable
    employees_df = employees_df.copy()
    employees_df["shift_time"] = employees_df["shift_time"].astype(str).str.strip()

    result: Dict[str, List[List[dict]]] = {}

    for shift, group in employees_df.groupby("shift_time"):
        shift = str(shift)
        employees = group.to_dict(orient="records")

        if len(employees) == 0:
            logger.warning("Shift %s has 0 employees – skipping.", shift)
            continue

        clusters = _geo_cluster(employees, max_capacity)
        result[shift] = clusters
        logger.info(
            "Shift %s: %d employees → %d clusters (cap=%d)",
            shift, len(employees), len(clusters), max_capacity,
        )

    return result


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _geo_cluster(employees: List[dict], max_capacity: int) -> List[List[dict]]:
    """
    Geographically cluster a list of employee dicts.
    Uses KMeans; splits any over-capacity cluster by simple greedy binning.
    """
    n = len(employees)

    if n <= max_capacity:
        # Single cluster – no need for KMeans
        return [employees]

    n_clusters = math.ceil(n / max_capacity)

    coords = np.array([[e["latitude"], e["longitude"]] for e in employees])

    km = KMeans(n_clusters=n_clusters, random_state=42, n_init="auto")
    labels = km.fit_predict(coords)

    # Build initial clusters from KMeans labels
    raw_clusters: Dict[int, List[dict]] = {}
    for label, emp in zip(labels, employees):
        raw_clusters.setdefault(int(label), []).append(emp)

    # Enforce capacity: split any over-capacity cluster
    final_clusters: List[List[dict]] = []
    for cluster in raw_clusters.values():
        if len(cluster) <= max_capacity:
            final_clusters.append(cluster)
        else:
            final_clusters.extend(_split_cluster(cluster, max_capacity))

    return final_clusters


def _split_cluster(employees: List[dict], max_capacity: int) -> List[List[dict]]:
    """Greedy split: chunk employees into groups of max_capacity."""
    return [
        employees[i : i + max_capacity]
        for i in range(0, len(employees), max_capacity)
    ]
