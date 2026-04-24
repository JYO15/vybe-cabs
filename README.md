# Vybe Cabs – Employee Transportation Routing & Deployment Engine

Internal decision engine for clustering employees into routes, generating
optimised pickup sequences, and assigning drivers by proximity.

---

## Architecture

```
vybe_cabs/
├── main.py                  ← FastAPI app (4 endpoints)
├── test_pipeline.py         ← Standalone integration test (no API needed)
├── requirements.txt
├── data/
│   ├── sample_employees.csv
│   ├── sample_drivers.csv
│   ├── sample_vehicles.csv
│   └── output/              ← auto-created; routes.csv + duties.csv written here
├── services/
│   ├── clustering.py        ← KMeans shift→geo clustering
│   ├── routing.py           ← Nearest-neighbour pickup ordering
│   ├── assignment.py        ← Driver assignment + duty creation
│   └── distance.py          ← Google Maps Distance Matrix API + Haversine fallback
├── models/
│   └── state.py             ← Pydantic models + in-memory app state
└── utils/
    ├── export.py            ← CSV export helpers
    └── validators.py        ← CSV shape validators
```

---

## Pipeline

```
Upload CSVs
    │
    ▼
cluster_employees()           Group by shift_time → KMeans geo-cluster
    │                         Enforce capacity cap (min vehicle capacity)
    ▼
generate_routes()             Nearest Neighbour heuristic per cluster
    │                         → ordered stop list + total distance
    ▼
assign_drivers_and_duties()   Filter by availability window
    │                         Pick closest driver (home → first pickup)
    │                         Pair vehicle, estimate start/end times
    ▼
Export CSV                    data/output/routes.csv + duties.csv
```

---

## Quick Start

### 1. Install

```bash
cd vybe_cabs
pip install -r requirements.txt
```

### 2. (Optional) Set Google Maps API Key

Without it, Haversine straight-line distances are used automatically.

```bash
export GOOGLE_MAPS_API_KEY="your_key_here"
```

### 3a. Run the standalone pipeline test (no server needed)

```bash
python3 test_pipeline.py
```

### 3b. Run the FastAPI server

```bash
uvicorn main:app --reload --port 8000
```

Interactive docs available at: http://localhost:8000/docs

---

## API Endpoints

| Method | Path              | Description                                  |
|--------|-------------------|----------------------------------------------|
| GET    | `/`               | Health check                                 |
| POST   | `/upload-data`    | Upload employees, drivers, vehicles CSVs     |
| POST   | `/generate-routes`| Run full pipeline                            |
| GET    | `/routes`         | Retrieve generated routes (JSON)             |
| GET    | `/duties`         | Retrieve driver duty plans (JSON)            |
| DELETE | `/reset`          | Clear all state                              |

### Upload-data (multipart form)

```bash
curl -X POST http://localhost:8000/upload-data \
  -F "employees=@data/sample_employees.csv" \
  -F "drivers=@data/sample_drivers.csv" \
  -F "vehicles=@data/sample_vehicles.csv"
```

### Generate routes

```bash
curl -X POST http://localhost:8000/generate-routes
```

### Fetch results

```bash
curl http://localhost:8000/routes | python3 -m json.tool
curl http://localhost:8000/duties | python3 -m json.tool
```

---

## Input CSV Schemas

### employees.csv

| Column     | Type   | Example    |
|------------|--------|------------|
| id         | string | E001       |
| latitude   | float  | 12.9716    |
| longitude  | float  | 77.5946    |
| shift_time | string | 08:00      |

### drivers.csv

| Column         | Type   | Example |
|----------------|--------|---------|
| id             | string | D001    |
| home_latitude  | float  | 12.955  |
| home_longitude | float  | 77.570  |
| available_from | string | 06:00   |
| available_to   | string | 12:00   |

### vehicles.csv

| Column    | Type    | Example |
|-----------|---------|---------|
| id        | string  | V001    |
| capacity  | integer | 6       |
| driver_id | string  | D001    |

---

## Output Schemas

### Route (GET /routes)

```json
{
  "route_id": "uuid",
  "shift_time": "08:00",
  "driver_id": "D001",
  "vehicle_id": "V001",
  "stops": [
    {"order": 1, "employee_id": "E016", "latitude": 12.94, "longitude": 77.58},
    {"order": 2, "employee_id": "E008", "latitude": 12.9482, "longitude": 77.5717}
  ],
  "total_distance_m": 14216.14,
  "dead_distance_m": 1989.05,
  "first_pickup": {"latitude": 12.94, "longitude": 77.58}
}
```

### Duty (GET /duties)

```json
{
  "duty_id": "uuid",
  "driver_id": "D001",
  "route_id": "uuid",
  "vehicle_id": "V001",
  "shift_time": "08:00",
  "estimated_start": "07:57",
  "estimated_end": "08:50",
  "duration_minutes": 50,
  "n_stops": 6,
  "dead_distance_m": 1989.05,
  "total_distance_m": 14216.14
}
```

---

## Key Design Decisions

| Decision | Reason |
|---|---|
| KMeans clustering | Fast, deterministic, scales well |
| Nearest Neighbour routing | O(n²) but instant for cab-scale routes (< 50 stops) |
| Haversine fallback | System works without Google Maps API key |
| In-memory cache on distance API | Avoids duplicate API calls for same origin/destination pairs |
| Min capacity across fleet | Conservative – ensures no vehicle is over-loaded |
| Driver assigned once per run | Prevents double-assignment across routes |

---

## Extending the System

- **Real DB**: Replace `models/state.py` `AppState` with SQLAlchemy sessions
- **OR-Tools TSP**: Drop in `services/routing.py` `_nearest_neighbour()` with a TSP solver for large routes
- **Multi-day scheduling**: Add `date` field to employees CSV and group by `(shift_time, date)`
- **Real-time driver location**: Replace `home_latitude/longitude` with live coordinates via WebSocket feed
