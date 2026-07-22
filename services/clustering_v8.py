"""
DBSCAN Geographic Clustering — v8
===================================
Replaces KMeans with DBSCAN for employee clustering.

Why DBSCAN over KMeans:
- No need to specify number of clusters upfront
- Finds natural geographic groupings
- Automatically marks outliers (employees too far from any cluster)
- Handles uneven density — dense urban zones vs sparse suburban zones
- Uses Haversine distance — no API calls during clustering

Output per cluster:
- employees list
- centroid (lat, lng)
- cluster_radius_km
- outlier flag
"""
import math, logging
import numpy as np
import pandas as pd
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Earth radius for Haversine in radians conversion
EARTH_R_KM = 6371.0


@dataclass
class EmployeeCluster:
    cluster_id: int
    employees: List[Dict]
    centroid_lat: float
    centroid_lng: float
    radius_km: float
    is_outlier: bool = False
    zone: str = ""

    @property
    def count(self): return len(self.employees)
    @property
    def female_count(self):
        return sum(1 for e in self.employees if e.get("gender","").lower() in ("female","f","woman","women"))
    @property
    def has_vip(self): return any(e.get("is_vip") for e in self.employees)


def dbscan_cluster(
    employees: List[Dict],
    eps_km: float = 3.0,        # cluster radius in km
    min_samples: int = 1,       # min employees to form a cluster (1 = no noise)
    max_per_cluster: int = 6,   # split clusters larger than this
) -> List[EmployeeCluster]:
    """
    Cluster employees by home location using DBSCAN + Haversine.

    Steps:
    1. DBSCAN with Haversine distance → natural geographic clusters
    2. Outliers (label=-1) become solo clusters
    3. Large clusters split by sub-clustering
    4. Returns list of EmployeeCluster objects

    All calculations local — zero API calls.
    """
    if not employees:
        return []

    if len(employees) <= max_per_cluster:
        # Too few employees to bother clustering
        return [_make_cluster(0, employees)]

    try:
        from sklearn.cluster import DBSCAN

        coords = np.array([[e.get("latitude", 0), e.get("longitude", 0)]
                           for e in employees])

        # Convert eps from km to radians for Haversine metric
        eps_rad = eps_km / EARTH_R_KM

        db = DBSCAN(
            eps        = eps_rad,
            min_samples= min_samples,
            algorithm  = "ball_tree",
            metric     = "haversine",
            n_jobs     = 1,
        ).fit(np.radians(coords))

        labels = db.labels_
        unique_labels = set(labels)
        logger.info("DBSCAN: %d employees → %d clusters (eps=%.1fkm)",
                    len(employees), len(unique_labels - {-1}), eps_km)

        clusters: List[EmployeeCluster] = []

        for label in sorted(unique_labels):
            indices = np.where(labels == label)[0]
            cluster_emps = [employees[i] for i in indices]

            if label == -1:
                # Outliers — each becomes its own cluster
                for emp in cluster_emps:
                    c = _make_cluster(len(clusters), [emp])
                    c.is_outlier = True
                    clusters.append(c)
            elif len(cluster_emps) <= max_per_cluster:
                clusters.append(_make_cluster(label, cluster_emps))
            else:
                # Split large cluster
                sub = _split_cluster(label, cluster_emps, max_per_cluster)
                clusters.extend(sub)

        logger.info("Final clusters: %d (including %d outlier solo clusters)",
                    len(clusters), sum(1 for c in clusters if c.is_outlier))
        return clusters

    except ImportError:
        logger.warning("scikit-learn not available, falling back to simple chunking")
        return _chunk_clusters(employees, max_per_cluster)
    except Exception as e:
        logger.error("DBSCAN failed: %s — falling back to chunking", e)
        return _chunk_clusters(employees, max_per_cluster)


def cluster_by_shift_and_location(
    employees_df: pd.DataFrame,
    time_column: str,
    office_lat: float,
    office_lng: float,
    eps_km: float = 3.0,
    max_per_cluster: int = 6,
) -> Dict[str, List[EmployeeCluster]]:
    """
    Full pipeline: group by shift time → DBSCAN each group → return clusters by shift.

    Returns: {shift_time: [EmployeeCluster, ...]}
    """
    result: Dict[str, List[EmployeeCluster]] = {}

    for shift_time, group in employees_df.groupby(time_column):
        emps = group.to_dict(orient="records")

        # Dynamic eps: denser zones need tighter clustering
        n = len(emps)
        dynamic_eps = min(eps_km, max(1.0, eps_km * (100 / max(n, 100))))

        clusters = dbscan_cluster(emps, eps_km=dynamic_eps, max_per_cluster=max_per_cluster)

        # Tag clusters with office distance
        for c in clusters:
            c.zone = _nearest_zone(c.centroid_lat, c.centroid_lng)

        result[str(shift_time)] = clusters
        logger.debug("Shift %s: %d employees → %d clusters", shift_time, n, len(clusters))

    return result


def cluster_quality_report(clusters: List[EmployeeCluster]) -> Dict:
    """Stats on clustering quality."""
    if not clusters:
        return {}
    sizes    = [c.count for c in clusters]
    outliers = sum(1 for c in clusters if c.is_outlier)
    return {
        "total_clusters":    len(clusters),
        "total_employees":   sum(sizes),
        "outlier_clusters":  outliers,
        "avg_cluster_size":  round(sum(sizes)/len(sizes), 1),
        "max_cluster_size":  max(sizes),
        "min_cluster_size":  min(sizes),
        "single_emp_clusters": sum(1 for s in sizes if s == 1),
        "full_clusters":     sum(1 for s in sizes if s >= 5),
    }


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_cluster(label: int, employees: List[Dict]) -> EmployeeCluster:
    lats = [e.get("latitude",  0) for e in employees]
    lngs = [e.get("longitude", 0) for e in employees]
    clat = sum(lats) / len(lats)
    clng = sum(lngs) / len(lngs)
    radius = max(
        (_haversine_km(clat, clng, la, lo) for la, lo in zip(lats, lngs)),
        default=0.0
    )
    return EmployeeCluster(
        cluster_id   = label,
        employees    = employees,
        centroid_lat = round(clat, 6),
        centroid_lng = round(clng, 6),
        radius_km    = round(radius, 2),
    )


def _split_cluster(label: int, employees: List[Dict],
                   max_per: int) -> List[EmployeeCluster]:
    """Split oversized cluster by sub-clustering with KMeans."""
    try:
        from sklearn.cluster import KMeans
        n = math.ceil(len(employees) / max_per)
        coords = np.array([[e.get("latitude",0), e.get("longitude",0)] for e in employees])
        km = KMeans(n_clusters=n, random_state=42, n_init="auto").fit(coords)
        sub: Dict[int, List] = {}
        for lbl, emp in zip(km.labels_, employees):
            sub.setdefault(int(lbl), []).append(emp)
        return [_make_cluster(label*100+i, emps) for i, emps in enumerate(sub.values())]
    except Exception:
        return [_make_cluster(label*100+i, employees[i:i+max_per])
                for i in range(0, len(employees), max_per)]


def _chunk_clusters(employees: List[Dict], max_per: int) -> List[EmployeeCluster]:
    return [_make_cluster(i, employees[i:i+max_per])
            for i in range(0, len(employees), max_per)]


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    R = EARTH_R_KM
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl  = math.radians(lat2-lat1), math.radians(lon2-lon1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))


# Bangalore zone reference for labelling
_ZONES = [
    ("Whitefield",12.9698,77.7500),("Marathahalli",12.9591,77.7009),
    ("HSR Layout",12.9116,77.6389),("Koramangala",12.9352,77.6245),
    ("Indiranagar",12.9784,77.6408),("BTM Layout",12.9166,77.6101),
    ("Electronic City",12.8450,77.6600),("Hebbal",13.0350,77.5970),
    ("Jayanagar",12.9250,77.5938),("JP Nagar",12.9063,77.5850),
    ("Bannerghatta",12.8892,77.5973),("Yelahanka",13.1005,77.5963),
    ("Rajajinagar",12.9900,77.5550),("Malleshwaram",13.0035,77.5710),
    ("Basavanagudi",12.9422,77.5741),("Vijayanagar",12.9715,77.5350),
    ("KR Puram",13.0050,77.6950),("Nagavara",13.0340,77.6236),
    ("Banaswadi",13.0100,77.6570),("Sarjapur Road",12.9000,77.6800),
    ("Manyata Tech Park",13.0461,77.6115),("Bellandur",12.9279,77.6773),
]

def _nearest_zone(lat: float, lng: float) -> str:
    return min(_ZONES, key=lambda z: _haversine_km(lat, lng, z[1], z[2]))[0]
