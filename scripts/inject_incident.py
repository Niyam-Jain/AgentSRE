"""
scripts/inject_incident.py

Injects synthetic observability data into Datadog to create a realistic
incident for demo purposes. Supports multiple scenarios.

Usage:
    python scripts/inject_incident.py                    # Default: db_driver_regression
    python scripts/inject_incident.py --scenario cert_expiry
    python scripts/inject_incident.py --scenario all
    python scripts/inject_incident.py --cleanup          # Not yet supported
"""

import argparse
from datetime import datetime, timedelta, timezone

import httpx

from agentsre.config import Settings

# ── Low-level helpers ──────────────────────────────────────────────────────────


def _now() -> datetime:
    return datetime.now(timezone.utc)


def make_log(
    message: str,
    status: str,
    timestamp: datetime,
    service: str,
    hostname: str = "prod-app-01",
) -> dict:
    return {
        "ddsource": "python",
        "ddtags": f"service:{service},env:production",
        "hostname": hostname,
        "message": message,
        "service": service,
        "status": status,
        "timestamp": timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def inject_logs(logs: list[dict], settings: Settings) -> None:
    url = f"https://http-intake.logs.{settings.dd_site}/api/v2/logs"
    headers = {"DD-API-KEY": settings.dd_api_key, "Content-Type": "application/json"}
    resp = httpx.post(url, headers=headers, json=logs, timeout=30)
    if resp.status_code == 202:
        print(f"    Injected {len(logs)} log entries")
    else:
        print(f"    WARNING: Logs injection returned {resp.status_code}: {resp.text[:300]}")


def inject_metric(
    metric: str,
    points: list[dict],
    tags: list[str],
    settings: Settings,
    metric_type: int = 3,  # 3 = gauge
) -> None:
    url = f"https://api.{settings.dd_site}/api/v2/series"
    headers = {"DD-API-KEY": settings.dd_api_key, "Content-Type": "application/json"}
    body = {
        "series": [
            {
                "metric": metric,
                "type": metric_type,
                "points": points,
                "tags": tags,
            }
        ]
    }
    resp = httpx.post(url, headers=headers, json=body, timeout=30)
    if resp.status_code in (200, 202):
        print(f"    Injected {len(points)} points for {metric}")
    else:
        print(f"    WARNING: Metric injection returned {resp.status_code}: {resp.text[:300]}")


def inject_event(
    title: str,
    text: str,
    timestamp: datetime,
    tags: list[str],
    settings: Settings,
) -> None:
    url = f"https://api.{settings.dd_site}/api/v1/events"
    headers = {"DD-API-KEY": settings.dd_api_key, "Content-Type": "application/json"}
    body = {
        "title": title,
        "text": text,
        "date_happened": int(timestamp.timestamp()),
        "tags": tags,
        "alert_type": "info",
        "source_type_name": "deployment",
    }
    resp = httpx.post(url, headers=headers, json=body, timeout=30)
    if resp.status_code in (200, 202):
        print(f"    Injected event: {title}")
    else:
        print(f"    WARNING: Event injection returned {resp.status_code}: {resp.text[:300]}")


# ── Scenario: db_driver_regression ────────────────────────────────────────────


def inject_db_driver_regression(settings: Settings) -> None:
    """
    Inject a database driver regression incident for payment-service.

    Timeline:
      T-35m  Deployment: pg-driver 4.1.9 → 4.2.1
      T-30m  Connection pool starts exhausting
      T-30m..now  Error logs, pool maxed at 20, p99 latency ~5s
    """
    now = _now()
    incident_start = now - timedelta(minutes=30)
    deploy_time = now - timedelta(minutes=35)

    print("Injecting db_driver_regression scenario...")

    # 1 / Deployment event
    print("  1/3  Injecting deployment event...")
    inject_event(
        title="Deployed payment-service v2.14.0",
        text=(
            "Automated deployment via CI/CD.\n\n"
            "Changes:\n"
            "- Upgraded pg-driver from 4.1.9 to 4.2.1\n"
            "- Updated fastapi to 0.115.2\n"
            "- Minor config cleanup"
        ),
        timestamp=deploy_time,
        tags=[
            "service:payment-service",
            "env:production",
            "version:2.14.0",
            "source:deploy",
        ],
        settings=settings,
    )

    # 2 / Logs
    print("  2/3  Injecting log entries...")
    logs: list[dict] = []

    # Normal logs before incident
    for i in range(5):
        t = incident_start - timedelta(minutes=10 + i * 2)
        logs.append(
            make_log(
                message=f"INFO: Payment processed successfully. Order #{98200 + i}. Duration: {100 + i * 10}ms",
                status="info",
                timestamp=t,
                service="payment-service",
            )
        )

    # Error / warning logs during incident
    incident_logs = [
        ("CRITICAL: Connection pool exhausted. Active connections: 20/20. Waiting requests: 47", "critical"),
        ("ERROR: Database query timed out after 5000ms on endpoint POST /api/v1/payments", "error"),
        ("WARNING: Connection pool utilization at 95%. Consider increasing pool size or checking for connection leaks.", "warning"),
        ("ERROR: Failed to acquire database connection: pool exhausted (pg-driver v4.2.1)", "error"),
        ("ERROR: Transaction aborted due to connection timeout. Retrying... (attempt 3/3)", "error"),
        ("ERROR: Payment processing failed for order #98245: database connection unavailable", "error"),
        ("CRITICAL: Connection pool exhausted. Active connections: 20/20. Waiting requests: 63", "critical"),
        ("ERROR: Health check failed: database ping timed out after 10000ms", "error"),
    ]

    for i, (msg, level) in enumerate(incident_logs):
        t = incident_start + timedelta(minutes=i * 3)
        logs.append(make_log(message=msg, status=level, timestamp=t, service="payment-service"))

    inject_logs(logs, settings)

    # 3 / Metrics
    print("  3/3  Injecting metrics...")

    # p99 latency: normal for first 30m, spiking for last 30m
    latency_points = []
    for i in range(60):
        t = now - timedelta(minutes=60 - i)
        value = float(150 + (i % 5) * 20) if t < incident_start else float(3800 + (i % 8) * 200)
        latency_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="trace.fastapi.request.duration.by.service.99p",
        points=latency_points,
        tags=["service:payment-service", "env:production"],
        settings=settings,
    )

    # Connection pool active connections
    pool_points = []
    for i in range(60):
        t = now - timedelta(minutes=60 - i)
        value = float(8 + (i % 5)) if t < incident_start else 20.0
        pool_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="db.pool.active_connections",
        points=pool_points,
        tags=["service:payment-service", "env:production"],
        settings=settings,
    )

    print("\n  Done. Data should appear in Datadog within 1-2 minutes.")
    print("  Trigger the 'db_driver_regression' scenario from the UI to investigate.")


# ── Scenario: cert_expiry ──────────────────────────────────────────────────────


def inject_cert_expiry(settings: Settings) -> None:
    """
    Inject a certificate expiry incident for auth-service.

    Timeline:
      T-20m  TLS certificate expires; mTLS handshakes start failing.
    """
    now = _now()
    incident_start = now - timedelta(minutes=20)

    print("Injecting cert_expiry scenario...")

    print("  1/2  Injecting log entries...")
    incident_logs = [
        "ERROR: TLS handshake failed: certificate has expired (CN=auth-service.internal)",
        "CRITICAL: mTLS connection to auth-service rejected: x509 certificate has expired",
        "ERROR: Downstream service auth-service returned 503: SSL certificate problem",
        "WARNING: Certificate for auth-service.internal expires in 0 days",
        "ERROR: Token validation failed: unable to reach auth-service (TLS error)",
        "CRITICAL: All auth-service replicas returning TLS errors. Service is unavailable.",
        "ERROR: JWT verification failed: cannot connect to JWKS endpoint (TLS handshake timeout)",
    ]

    logs = [
        make_log(
            message=msg,
            status="critical" if "CRITICAL" in msg else ("warning" if "WARNING" in msg else "error"),
            timestamp=incident_start + timedelta(minutes=i * 2),
            service="auth-service",
        )
        for i, msg in enumerate(incident_logs)
    ]
    inject_logs(logs, settings)

    print("  2/2  Injecting metrics...")
    error_points = []
    for i in range(40):
        t = now - timedelta(minutes=40 - i)
        value = 0.01 if t < incident_start else min(0.45 + (i % 3) * 0.05, 0.95)
        error_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="trace.fastapi.request.errors.rate",
        points=error_points,
        tags=["service:auth-service", "env:production"],
        settings=settings,
    )

    print("\n  Done.")


# ── Scenario: rate_limit (stub) ────────────────────────────────────────────────


def inject_rate_limit(settings: Settings) -> None:
    """Inject upstream rate limit change for api-gateway. Stub — extend as needed."""
    now = _now()
    incident_start = now - timedelta(minutes=15)

    print("Injecting rate_limit scenario...")

    logs = [
        make_log(
            message=msg,
            status="error",
            timestamp=incident_start + timedelta(minutes=i * 2),
            service="api-gateway",
        )
        for i, msg in enumerate([
            "ERROR: Upstream payment processor returned 429 Too Many Requests",
            "ERROR: Rate limit exceeded for /v2/charges — retry after 60s",
            "WARNING: 429 response rate from payment-processor-api is 34%. Circuit breaker threshold: 10%.",
            "ERROR: Payment processing request throttled. Queue depth: 312",
            "CRITICAL: Sustained 429s from payment-processor-api. Enabling fallback queue.",
        ])
    ]
    inject_logs(logs, settings)

    count_points = []
    for i in range(30):
        t = now - timedelta(minutes=30 - i)
        value = float(i % 3) if t < incident_start else float(40 + (i % 5) * 20)
        count_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="http.status_code.429.count",
        points=count_points,
        tags=["service:api-gateway", "env:production"],
        settings=settings,
    )

    print("\n  Done.")


# ── Scenario: memory_leak ──────────────────────────────────────────────────────


def inject_memory_leak(settings: Settings) -> None:
    """Inject memory leak incident for search-service."""
    now = _now()
    incident_start = now - timedelta(minutes=45)

    print("Injecting memory_leak scenario...")

    logs = [
        make_log(
            message=msg,
            status="critical" if "CRITICAL" in msg else "warning",
            timestamp=incident_start + timedelta(minutes=i * 5),
            service="search-service",
        )
        for i, msg in enumerate([
            "WARNING: Heap usage at 72% (5.76 GB / 8 GB). LRU cache size: 2.1M entries.",
            "WARNING: Heap usage at 81% (6.48 GB / 8 GB). GC pressure increasing.",
            "CRITICAL: Heap usage at 94% (7.52 GB / 8 GB). OOM kill imminent.",
            "CRITICAL: Process killed by OOM killer. Restarting pod.",
            "WARNING: Heap usage at 78% after restart. Cache not being evicted.",
        ])
    ]
    inject_logs(logs, settings)

    mem_points = []
    for i in range(50):
        t = now - timedelta(minutes=50 - i)
        if t < incident_start:
            value = 55.0 + i * 0.3
        else:
            elapsed = (t - incident_start).seconds // 60
            value = min(94.5, 75.0 + elapsed * 0.8)
        mem_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="system.mem.used.pct",
        points=mem_points,
        tags=["service:search-service", "env:production"],
        settings=settings,
    )

    print("\n  Done.")


# ── Scenario: cascading_dns ─────────────────────────────────────────────────────



def inject_cascading_dns(settings: Settings) -> None:
    """
    Inject a cascading DNS failure scenario.

    Timeline:
      T-25m  search-service v3.8.0 deployed with product reindex + URL validation
      T-20m  CoreDNS query rate spikes to 4,200 qps (normal: 200 qps)
      T-15m  notification-service DNS resolution starts failing
      T-15m..now  Email delivery failures, push notification failures
    """
    now = _now()
    deploy_time = now - timedelta(minutes=25)
    incident_start = now - timedelta(minutes=15)

    print("Injecting cascading_dns scenario...")

    # 1 / Deployment event for search-service (the root cause trigger)
    print("  1/4  Injecting deployment event...")
    inject_event(
        title="Deployed search-service v3.8.0",
        text=(
            "Automated deployment via CI/CD.\n\n"
            "Changes:\n"
            "- Product catalog reindex with URL validation enabled\n"
            "- Validates 12.4M product image URLs by DNS resolution\n"
            "- New batch crawling pipeline for product freshness"
        ),
        timestamp=deploy_time,
        tags=["service:search-service", "env:production", "version:3.8.0", "source:deploy"],
        settings=settings,
    )

    # 2 / Logs for notification-service (the visible symptom)
    print("  2/4  Injecting notification-service logs...")
    notif_logs = [
        ("ERROR: Failed to send email notification: Connection timed out after 10000ms to smtp.sendgrid.net", "error"),
        ("ERROR: Email delivery failed for order #45892: getaddrinfo ETIMEOUT smtp.sendgrid.net", "error"),
        ("ERROR: DNS resolution failed for smtp.sendgrid.net: SERVFAIL", "error"),
        ("WARNING: Retry 3/3 failed for notification batch #7234: all endpoints unreachable", "warning"),
        ("ERROR: Failed to send email notification: Connection timed out after 10000ms to smtp.sendgrid.net", "error"),
        ("ERROR: Push notification delivery failed: DNS lookup timed out for fcm.googleapis.com", "error"),
        ("CRITICAL: Notification pipeline stalled: 847 messages in dead letter queue", "critical"),
        ("ERROR: Health check failed: unable to resolve smtp.sendgrid.net", "error"),
    ]
    logs = [
        make_log(
            message=msg, status=level,
            timestamp=incident_start + timedelta(minutes=i * 2),
            service="notification-service",
        )
        for i, (msg, level) in enumerate(notif_logs)
    ]
    inject_logs(logs, settings)

    # 3 / Logs for search-service (the hidden root cause)
    print("  3/4  Injecting search-service logs...")
    search_logs = [
        ("INFO: Elasticsearch reindex started: crawling 12.4M product URLs", "info"),
        ("DEBUG: DNS lookup for product-image-cdn.example.com (batch 4821/12400)", "info"),
        ("WARNING: CoreDNS query rate at 4,200 qps (threshold: 1,000 qps)", "warning"),
        ("INFO: URL validation: resolving 850 unique hostnames in batch 4822", "info"),
        ("DEBUG: DNS lookup for product-image-cdn.example.com (batch 4823/12400)", "info"),
    ]
    logs2 = [
        make_log(
            message=msg, status=level,
            timestamp=deploy_time + timedelta(minutes=3 + i * 2),
            service="search-service",
        )
        for i, (msg, level) in enumerate(search_logs)
    ]
    inject_logs(logs2, settings)

    # 4 / Metrics
    print("  4/4  Injecting metrics...")

    # notification error rate: 0% then jumps to 78%
    err_points = []
    for i in range(40):
        t = now - timedelta(minutes=40 - i)
        value = 0.01 if t < incident_start else 0.78 + (i % 3) * 0.02
        err_points.append({"timestamp": int(t.timestamp()), "value": min(value, 0.85)})

    inject_metric(
        metric="notification.delivery.error_rate",
        points=err_points,
        tags=["service:notification-service", "env:production"],
        settings=settings,
    )

    # DNS resolution latency
    dns_points = []
    for i in range(40):
        t = now - timedelta(minutes=40 - i)
        value = 3.0 if t < incident_start else 10000.0
        dns_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="dns.resolution.latency_ms",
        points=dns_points,
        tags=["service:notification-service", "env:production"],
        settings=settings,
    )

    # CoreDNS query rate
    dns_qps_points = []
    for i in range(40):
        t = now - timedelta(minutes=40 - i)
        value = 200.0 if t < deploy_time else 4200.0 + (i % 5) * 50
        dns_qps_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="dns.coredns.query_rate",
        points=dns_qps_points,
        tags=["env:production"],
        settings=settings,
    )

    print("\n  Done. Cascading DNS scenario injected.")


# ── Scenario: phantom_latency ──────────────────────────────────────────────────


def inject_phantom_latency(settings: Settings) -> None:
    """
    Inject a phantom latency scenario -- gradual degradation with NO errors.

    Timeline:
      T-3h   Feature flag 'large_order_cache' enabled in order-service
      T-3h..now  Redis memory grows, cache evictions start, payment-service
                 cache hit rate drops gradually, latency ramps smoothly
    """
    now = _now()
    ramp_start = now - timedelta(hours=3)

    print("Injecting phantom_latency scenario...")

    # 1 / Feature flag event
    print("  1/4  Injecting feature flag event...")
    inject_event(
        title="Feature flag change: large_order_cache enabled",
        text=(
            "Feature flag 'large_order_cache' enabled for order-service via LaunchDarkly.\n\n"
            "Effect: Order cache entries now include full line item serialization.\n"
            "Expected cache entry size increase: 2.1KB -> 48.3KB"
        ),
        timestamp=ramp_start,
        tags=["service:order-service", "env:production", "source:feature-flag"],
        settings=settings,
    )

    # 2 / Payment-service logs (INFO/WARNING only -- NO errors)
    print("  2/4  Injecting payment-service logs...")
    pay_logs = [
        ("INFO: Payment processed for order #55123. Duration: 1,650ms (cache miss: session lookup)", "info"),
        ("WARNING: Slow request detected: POST /api/v1/payments took 1,820ms (SLA: 500ms)", "warning"),
        ("INFO: Cache miss for session:user:98234. Falling back to database lookup. DB query: 420ms", "info"),
        ("INFO: Payment processed for order #55124. Duration: 1,740ms (cache miss: session lookup)", "info"),
        ("WARNING: Cache hit rate dropped to 34% (expected: 95%+). Investigate Redis capacity.", "warning"),
        ("INFO: Payment processed for order #55125. Duration: 210ms (cache hit)", "info"),
    ]
    logs = [
        make_log(
            message=msg, status=level,
            timestamp=now - timedelta(minutes=30 - i * 5),
            service="payment-service",
        )
        for i, (msg, level) in enumerate(pay_logs)
    ]
    inject_logs(logs, settings)

    # 3 / Order-service logs (the hidden cause)
    print("  3/4  Injecting order-service logs...")
    order_logs = [
        ("INFO: Feature flag 'large_order_cache' enabled via LaunchDarkly at 11:42 UTC", "info"),
        ("INFO: Order cache entry size increased: avg 2.1KB -> 48.3KB (serialized order with line items)", "info"),
        ("WARNING: Redis memory usage: 3.8GB / 4.0GB (maxmemory). Eviction policy: allkeys-lru", "warning"),
    ]
    logs2 = [
        make_log(
            message=msg, status=level,
            timestamp=ramp_start + timedelta(minutes=i * 30),
            service="order-service",
        )
        for i, (msg, level) in enumerate(order_logs)
    ]
    inject_logs(logs2, settings)

    # 4 / Metrics -- SMOOTH RAMP, not a spike
    print("  4/4  Injecting metrics (smooth ramp over 3 hours)...")

    # p99 latency: 200ms -> 1800ms over 180 minutes (smooth ramp)
    latency_points = []
    for i in range(180):
        t = ramp_start + timedelta(minutes=i)
        # Smooth ramp: 200 + (1600 * (i/180)^1.5) for a gentle curve
        progress = i / 180.0
        value = 200.0 + 1600.0 * (progress ** 1.5) + (i % 5) * 8
        latency_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="trace.fastapi.request.duration.by.service.99p",
        points=latency_points,
        tags=["service:payment-service", "env:production"],
        settings=settings,
    )

    # Cache hit rate: 95% -> 34% over 3 hours
    cache_points = []
    for i in range(180):
        t = ramp_start + timedelta(minutes=i)
        progress = i / 180.0
        value = max(34.0, 95.0 - 61.0 * (progress ** 1.3)) + (i % 3) * 0.5
        cache_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="cache.hit_rate",
        points=cache_points,
        tags=["service:payment-service", "env:production"],
        settings=settings,
    )

    # Redis memory: 2.1GB -> 3.9GB over 3 hours
    mem_points = []
    for i in range(180):
        t = ramp_start + timedelta(minutes=i)
        progress = i / 180.0
        value = 2.1e9 + 1.8e9 * progress
        mem_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="redis.memory.used_bytes",
        points=mem_points,
        tags=["env:production"],
        settings=settings,
    )

    # Redis evictions: 0 for 2 hours, then ramps to 450/min
    eviction_points = []
    for i in range(180):
        t = ramp_start + timedelta(minutes=i)
        if i < 120:
            value = 0.0
        else:
            value = float((i - 120) * 7.5)  # ramps to ~450 at minute 180
        eviction_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="redis.evictions.count",
        points=eviction_points,
        tags=["env:production"],
        settings=settings,
    )

    print("\n  Done. Phantom latency scenario injected (smooth 3-hour ramp).")


# ── Scenario: time_bomb ────────────────────────────────────────────────────────


def inject_time_bomb(settings: Settings) -> None:
    """
    Inject a delayed deployment failure (JWT key rotation time bomb).

    Timeline:
      T-4h    Deployment with JWT key rotation. Everything green.
      T-4h..T-30m  Normal operation (old + new keys both accepted)
      T-30m   Grace period expires. Old key revoked. 403 errors spike.
    """
    now = _now()
    deploy_time = now - timedelta(hours=4)
    grace_expiry = now - timedelta(minutes=30)

    print("Injecting time_bomb scenario...")

    # 1 / Deployment event from 4 HOURS ago
    print("  1/3  Injecting deployment event (T-4h)...")
    inject_event(
        title="Deployed auth-service v4.2.0",
        text=(
            "Automated deployment via CI/CD.\n\n"
            "Changes:\n"
            "- JWT signing key rotation: key-2025-05-old -> key-2025-05-new\n"
            "- Grace period: 4 hours (old key accepted until 14:00 UTC)\n"
            "- Updated auth middleware to support dual-key validation"
        ),
        timestamp=deploy_time,
        tags=[
            "service:auth-service", "env:production", "version:4.2.0",
            "source:deploy", "jwt-rotation:true",
        ],
        settings=settings,
    )

    # 2 / Logs -- two batches at different times
    print("  2/3  Injecting logs (T-4h deployment + T-30m errors)...")

    # Batch 1: Deployment success logs from 4 hours ago
    deploy_logs = [
        ("INFO: Deployment auth-service v4.2.0 complete. JWT signing key rotated: key-2025-05-old -> key-2025-05-new", "info"),
        ("INFO: Grace period configured: old key 'key-2025-05-old' will be accepted until 14:00 UTC (4 hours)", "info"),
        ("INFO: All health checks passing. Token issuance using new key confirmed.", "info"),
        ("INFO: Grace period active: 2 keys valid (key-2025-05-old, key-2025-05-new). Old key revocation at 14:00 UTC.", "info"),
    ]
    logs_batch1 = [
        make_log(
            message=msg, status=level,
            timestamp=deploy_time + timedelta(minutes=i * 2),
            service="auth-service",
        )
        for i, (msg, level) in enumerate(deploy_logs)
    ]

    # Batch 2: Error logs from last 30 minutes (after grace period expired)
    error_logs = [
        ("ERROR: JWT validation failed: signature verification error (kid: key-2025-05-old, expected: key-2025-05-new)", "error"),
        ("ERROR: 403 Forbidden returned to client iOS/3.2.1: invalid token signature", "error"),
        ("ERROR: JWT validation failed: signing key 'key-2025-05-old' has been revoked (grace period expired at 14:00 UTC)", "error"),
        ("CRITICAL: Auth failure rate at 43%: 2,847 requests rejected in last 5 minutes", "critical"),
        ("ERROR: 403 Forbidden returned to client Android/3.1.8: invalid token signature", "error"),
        ("ERROR: JWT validation failed: signature verification error (kid: key-2025-05-old)", "error"),
        ("WARNING: Token refresh endpoint receiving 12x normal traffic (clients retrying after 403)", "warning"),
        ("ERROR: 403 Forbidden returned to client web/2.14.0: invalid token signature", "error"),
        ("INFO: New tokens being issued with kid: key-2025-05-new (signing key rotation complete)", "info"),
        ("ERROR: Legacy mobile client v2.x not handling 403 -> token refresh flow correctly, returning user to login screen", "error"),
    ]
    logs_batch2 = [
        make_log(
            message=msg, status=level,
            timestamp=grace_expiry + timedelta(minutes=i * 3),
            service="auth-service",
        )
        for i, (msg, level) in enumerate(error_logs)
    ]

    inject_logs(logs_batch1 + logs_batch2, settings)

    # 3 / Metrics
    print("  3/3  Injecting metrics...")

    # Auth error rate: 0% for 4 hours, then jumps to 43%
    err_points = []
    for i in range(270):  # 4.5 hours of data
        t = deploy_time + timedelta(minutes=i)
        if t < grace_expiry:
            value = 0.005 + (i % 3) * 0.002  # near-zero noise
        else:
            value = 0.43 + (i % 5) * 0.01
        err_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="auth.request.error_rate",
        points=err_points,
        tags=["service:auth-service", "env:production", "status:403"],
        settings=settings,
    )

    # Token refresh rate: normal 50/min, spikes to 600/min
    refresh_points = []
    for i in range(270):
        t = deploy_time + timedelta(minutes=i)
        value = 50.0 + (i % 4) * 5 if t < grace_expiry else 600.0 + (i % 8) * 20
        refresh_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="auth.token_refresh.rate",
        points=refresh_points,
        tags=["service:auth-service", "env:production"],
        settings=settings,
    )

    # JWT validation failures: 0, then 500+/min
    jwt_points = []
    for i in range(270):
        t = deploy_time + timedelta(minutes=i)
        value = 0.0 if t < grace_expiry else 500.0 + (i % 10) * 15
        jwt_points.append({"timestamp": int(t.timestamp()), "value": value})

    inject_metric(
        metric="auth.jwt.validation.failures",
        points=jwt_points,
        tags=["service:auth-service", "env:production"],
        settings=settings,
    )

    print("\n  Done. Time bomb scenario injected (4-hour delayed failure).")


# ── Registry ───────────────────────────────────────────────────────────────────


SCENARIOS: dict[str, object] = {
    "db_driver_regression": inject_db_driver_regression,
    "cert_expiry":          inject_cert_expiry,
    "rate_limit":           inject_rate_limit,
    "memory_leak":          inject_memory_leak,
    "cascading_dns":        inject_cascading_dns,
    "phantom_latency":      inject_phantom_latency,
    "time_bomb":            inject_time_bomb,
}



# ── Entry point ────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="Inject demo incident data into Datadog")
    parser.add_argument(
        "--scenario",
        default="db_driver_regression",
        choices=[*SCENARIOS.keys(), "all"],
        help="Which scenario to inject (default: db_driver_regression)",
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="Remove previously injected data (not yet supported)",
    )
    args = parser.parse_args()

    if args.cleanup:
        print("Cleanup is not yet supported — Datadog does not expose a delete API for logs/metrics.")
        return

    settings = Settings()

    if args.scenario == "all":
        for name, fn in SCENARIOS.items():
            fn(settings)  # type: ignore[operator]
            print()
    else:
        SCENARIOS[args.scenario](settings)  # type: ignore[operator]


if __name__ == "__main__":
    main()
