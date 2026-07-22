[README.md](https://github.com/user-attachments/files/30260902/README.md)

# Vybe Cabs — Enterprise Employee Transportation Platform (v8)

Multi-company employee transportation scheduling and operations platform built for Indian IT/BPO companies. Handles trip chain scheduling, women safety compliance, ML-driven driver scoring, and real-time tracking across a multi-tenant architecture.

> **Note:** `main` branch currently holds v4 (legacy). This `v8` branch is the current, actively developed version — a full rewrite with trip chain scheduling, 3-layer distance architecture, and DBSCAN clustering.

## What's New in v8

- **3-layer distance architecture** — Haversine (instant, local) → OSRM (free, real roads) → Google Maps (live traffic, only on committed trips)
- **DBSCAN clustering** replacing KMeans for demand zoning
- **SQLite distance cache** (24hr TTL) — cuts Google Maps calls from 500+ to ~170 per run
- **Dead km violations fixed** — road factor 1.35 applied to Haversine checks
- Scheduling time reduced from **30 minutes → 2–10 seconds**

## Core Features (carried from v5–v7)

- **Trip Chain Scheduler** — continuous login/logout trips per vehicle across a 12–15hr shift
- **Multi-tenant architecture** — full isolation per company, 40+ config parameters each
- **Intelligence Engine** — pre-scheduling ops manager analysis with fleet readiness scoring
- **Women safety engine** — 6 auto-applied trigger rules with escort assignment
- **ML driver scoring & demand prediction**
- **Multi-objective optimizer** — balances cost, SLA, and safety
- **Real-time event engine** with WebSocket live tracking
- **Twilio notifications** (dry-run mode)
- 35+ REST API endpoints (FastAPI)

## Tech Stack

- **Backend:** FastAPI, SQLAlchemy (SQLite/PostgreSQL)
- **Clustering/ML:** scikit-learn (DBSCAN), custom driver scoring models
- **Distance/Routing:** OSRM, Google Maps Distance Matrix API, geopy (Haversine)
- **Dashboard:** HTML/JS with Leaflet + OpenStreetMap for zone visualization

## Project Structure

```
vybe_cabs/
├── main.py                     # FastAPI app, all endpoints
├── config/company_config.py    # Per-company dynamic config
├── services/
│   ├── distance_cache.py       # SQLite cache (24hr TTL)
│   ├── osrm.py                 # OSRM integration
│   ├── distance.py             # 3-layer distance controller
│   ├── clustering_v8.py        # DBSCAN clustering
│   ├── safety.py                # Women safety rules
│   ├── escort.py
│   ├── tracking.py             # WebSocket GPS tracking
│   ├── notifications.py        # Twilio SMS/WhatsApp (dry-run)
│   ├── scheduler/               # Trip chain scheduler, demand builder, duty generator
│   ├── tenant/                  # Multi-company registry
│   ├── intelligence/            # Pre-scheduling ops analysis
│   ├── ml/                      # Driver scoring, demand prediction
│   └── events/                  # Real-time event handling
├── models/state.py             # Pydantic models
├── database/models.py          # SQLAlchemy ORM
├── utils/
└── data/
    ├── companies/               # Per-company JSON configs
    └── sample_*.csv             # Test data (1000 employees, 300 vehicles, 50 escorts)
```

## Setup

```powershell
# Set your Google Maps API key
$env:GOOGLE_MAPS_API_KEY="your-key-here"

# (Optional) point to a self-hosted OSRM instance
$env:OSRM_URL="http://localhost:5000"

# Install dependencies
pip install -r requirements.txt

# Run (production — no reload, avoids duplicate API calls)
uvicorn main:app --port 8000 --host 0.0.0.0
```

Open `vybe_dashboard_v7.html` in a browser (filename predates v8 but contains all current dashboard features).

## Diagnostic Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /` | Health check |
| `GET /distance-status` | 3-layer distance architecture status |
| `GET /osrm-status` | OSRM server reachability |
| `GET /cache-stats` | Distance cache entries by source |
| `GET /docs` | Full Swagger API docs |
| `GET /companies` | List registered companies |
| `DELETE /cache-clear` | Clear stale cache entries |

## Roadmap

- Self-hosted OSRM via Docker
- Deploy to Render/Railway + PostgreSQL
- WhatsApp duty notifications
- OR-Tools VRP stop optimization
- Historical reports + billing PDF export
- Driver PWA for GPS tracking
- Multi-office per company
- Karnataka compliance export

---
**Company:** Vybe Cabs OPC Private Limited, Bengaluru
