"""
demo/demo-app/app.py

Tiny instrumented service that generates real Datadog APM traces and logs.

Run with:
    DD_SERVICE=payment-service DD_ENV=production ddtrace-run python demo/demo-app/app.py

Or use the injection script instead (scripts/inject_incident.py) — it pushes
the same data without needing a running service.
"""

import random
import time

import uvicorn
from fastapi import FastAPI, HTTPException

app = FastAPI(title="payment-service demo")

# Simulate connection pool state — mutated by the /admin/break endpoint
_pool_exhausted = False
_pool_active = 8


@app.get("/health")
def health():
    if _pool_exhausted:
        raise HTTPException(status_code=503, detail="Database connection pool exhausted")
    return {"status": "ok", "pool_active": _pool_active, "pool_max": 20}


@app.post("/api/v1/payments")
def process_payment(order_id: int = 0):
    """Simulate payment processing with a database round-trip."""
    if _pool_exhausted:
        # Simulate connection wait timeout
        time.sleep(5.0)
        raise HTTPException(
            status_code=503,
            detail=f"Failed to acquire database connection: pool exhausted (pg-driver v4.2.1)",
        )

    # Normal path: 100-200ms simulated DB latency
    latency = random.uniform(0.1, 0.2)
    time.sleep(latency)
    return {"status": "processed", "order_id": order_id or random.randint(90000, 99999)}


@app.get("/api/v1/payments/status/{order_id}")
def payment_status(order_id: int):
    if _pool_exhausted:
        time.sleep(5.0)
        raise HTTPException(503, "Database unavailable")
    time.sleep(random.uniform(0.05, 0.15))
    return {"order_id": order_id, "status": "completed"}


# ── Admin endpoints for demo control ──────────────────────────────────────────


@app.post("/admin/break")
def break_pool():
    """Exhaust the connection pool to simulate the incident."""
    global _pool_exhausted, _pool_active
    _pool_exhausted = True
    _pool_active = 20
    return {"message": "Connection pool exhausted. Incident active."}


@app.post("/admin/restore")
def restore_pool():
    """Restore the connection pool."""
    global _pool_exhausted, _pool_active
    _pool_exhausted = False
    _pool_active = random.randint(8, 12)
    return {"message": "Connection pool restored."}


@app.get("/admin/status")
def pool_status():
    return {"pool_exhausted": _pool_exhausted, "pool_active": _pool_active, "pool_max": 20}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8001, log_level="info")
