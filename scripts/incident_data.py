"""
scripts/incident_data.py

All 34 seed incidents and their runbooks for ClickHouse seeding.
"""

from datetime import datetime, timedelta

NOW = datetime.utcnow()


def _ago(days: int) -> datetime:
    return NOW - timedelta(days=days)


# fmt: off
INCIDENTS = [
    # === PAYMENT-SERVICE: Connection pool cluster (3 incidents) ===
    {
        "service": "payment-service", "severity": "P1",
        "title": "pg-driver connection pool leak",
        "description": "payment-service p99 latency spiked to 4.5s. Database queries were timing out. Logs showed 'connection pool exhausted' errors across all pods.",
        "root_cause": "pg-driver v4.2.0 introduced a connection pool leak in async mode. Connections were not being returned to the pool after query completion.",
        "resolution": "Rolled back pg-driver from v4.2.0 to v4.1.9. Pool leak was fixed in v4.2.2.",
        "duration_minutes": 45, "created_at": _ago(21),
        "tags": ["database", "connection-pool", "driver-upgrade", "latency"],
    },
    {
        "service": "payment-service", "severity": "P2",
        "title": "Connection pool exhaustion under peak traffic",
        "description": "payment-service intermittent 500 errors during peak traffic. Database connection count was maxing out at the configured limit of 20.",
        "root_cause": "Connection pool max size was set to 20, insufficient for peak traffic of 500 req/s. Each request held a connection for the full request lifecycle instead of releasing after query.",
        "resolution": "Increased pool size to 50 and implemented connection release after query completion instead of request completion.",
        "duration_minutes": 90, "created_at": _ago(60),
        "tags": ["database", "connection-pool", "capacity", "peak-traffic"],
    },
    {
        "service": "order-service", "severity": "P1",
        "title": "Cascading timeouts from DDL migration",
        "description": "order-service experienced cascading timeouts during a deployment. All downstream services reported elevated latency.",
        "root_cause": "Database migration added an index on a 500M row table, locking writes for 47 seconds. The connection pool filled up waiting for the lock, causing timeouts across all services sharing the database.",
        "resolution": "Switched to online DDL migration using pt-online-schema-change. Added deployment guardrails to prevent long-running DDL during peak hours.",
        "duration_minutes": 55, "created_at": _ago(120),
        "tags": ["database", "connection-pool", "migration", "deployment", "cascading-failure"],
    },
    # === PAYMENT-SERVICE: Other (3 incidents) ===
    {
        "service": "payment-service", "severity": "P1",
        "title": "Stripe API timeout causing payment failures",
        "description": "Payment processing failing for 30% of transactions. Stripe API calls timing out after 30s. Customer-facing checkout pages showing generic error.",
        "root_cause": "Stripe experienced a partial outage in their US-East region affecting API response times. Our timeout was set to 30s but Stripe was responding in 45-60s.",
        "resolution": "Implemented circuit breaker pattern for Stripe calls. Added fallback to retry with exponential backoff. Increased timeout to 60s with circuit breaker threshold at 50% failure rate.",
        "duration_minutes": 120, "created_at": _ago(35),
        "tags": ["upstream-dependency", "stripe", "timeout", "payments"],
    },
    {
        "service": "payment-service", "severity": "P2",
        "title": "Currency conversion rounding error",
        "description": "Financial reconciliation showing $0.01-$0.03 discrepancies on ~5% of international transactions. Total discrepancy accumulated to $2,340 over 2 weeks.",
        "root_cause": "Currency conversion was using floating-point arithmetic instead of decimal. IEEE 754 rounding errors accumulated across multi-step conversions (USD->EUR->GBP).",
        "resolution": "Switched all currency calculations to Python Decimal type with ROUND_HALF_UP. Added reconciliation check that flags transactions with >$0.001 rounding discrepancy.",
        "duration_minutes": 30, "created_at": _ago(75),
        "tags": ["financial", "currency", "rounding", "data-integrity"],
    },
    {
        "service": "payment-service", "severity": "P1",
        "title": "Idempotency key collision causing duplicate charges",
        "description": "3 customers reported being charged twice for the same order. Investigation found duplicate payment records with different idempotency keys for the same order ID.",
        "root_cause": "Retry logic was generating a new idempotency key on each retry attempt instead of reusing the original key. When Stripe returned a timeout but actually processed the payment, the retry created a second charge.",
        "resolution": "Fixed idempotency key generation to be deterministic based on order ID + attempt number. Added deduplication check before creating payment intent.",
        "duration_minutes": 25, "created_at": _ago(90),
        "tags": ["payments", "idempotency", "duplicate", "retry-logic"],
    },
    # === AUTH-SERVICE (5 incidents) ===
    {
        "service": "auth-service", "severity": "P1",
        "title": "TLS certificate expired on internal mTLS",
        "description": "auth-service returning 503 for all requests. Mutual TLS handshake failing between API gateway and auth-service. Error: 'certificate has expired'.",
        "root_cause": "Internal mTLS certificate expired. Certificate rotation automation failed silently 3 days prior due to a Vault token expiration. No alerting on cert expiry was configured.",
        "resolution": "Manually rotated the certificate using Vault CLI. Fixed the Vault token renewal cronjob. Added certificate expiry monitoring with 30-day warning alerts.",
        "duration_minutes": 35, "created_at": _ago(14),
        "tags": ["tls", "certificate", "expiry", "mtls", "vault"],
    },
    {
        "service": "auth-service", "severity": "P2",
        "title": "JWT validation failure after key rotation",
        "description": "Intermittent 401 errors across all services. Approximately 15% of authenticated requests failing JWT validation. Error: 'invalid signature'.",
        "root_cause": "JWT signing key was rotated but the JWKS endpoint cache TTL was 1 hour. Services with cached old keys rejected tokens signed with the new key. Clock skew of 3 seconds between auth-service and API gateway also contributed.",
        "resolution": "Implemented dual-key validation during rotation window. Reduced JWKS cache TTL to 5 minutes. Added NTP sync verification to deployment checklist.",
        "duration_minutes": 60, "created_at": _ago(45),
        "tags": ["jwt", "key-rotation", "authentication", "cache", "clock-skew"],
    },
    {
        "service": "auth-service", "severity": "P2",
        "title": "LDAP connection pool timeout",
        "description": "Enterprise SSO login failing intermittently. LDAP queries timing out after 5s. Active Directory server responding but connection pool showing 0 available connections.",
        "root_cause": "LDAP connection pool was leaking connections when Active Directory returned partial results with a referral. The referral-following code path didn't release the connection back to the pool.",
        "resolution": "Fixed connection release in the referral handling code path. Added connection pool monitoring and auto-recovery when available connections drop below 20%.",
        "duration_minutes": 80, "created_at": _ago(100),
        "tags": ["ldap", "connection-pool", "sso", "active-directory"],
    },
    {
        "service": "auth-service", "severity": "P3",
        "title": "OAuth token cache race condition",
        "description": "Occasional duplicate session creation for OAuth login flow. Users seeing brief flash of wrong account data before correct session loads.",
        "root_cause": "Race condition in OAuth callback handler. When two tabs completed OAuth flow simultaneously, the token cache write from tab A was overwritten by tab B before session creation completed.",
        "resolution": "Added distributed lock on OAuth state parameter during token exchange. Implemented compare-and-swap for session cache writes.",
        "duration_minutes": 15, "created_at": _ago(130),
        "tags": ["oauth", "race-condition", "cache", "session"],
    },
    {
        "service": "auth-service", "severity": "P2",
        "title": "Rate limiter blocking legitimate logins",
        "description": "Customer support flooded with 'account locked' complaints. Rate limiter was blocking login attempts from shared corporate IP addresses.",
        "root_cause": "Rate limiter was configured per-IP with a limit of 10 attempts/minute. Corporate NAT gateways with 500+ employees behind a single IP were hitting the limit during morning login surge.",
        "resolution": "Changed rate limiting strategy from per-IP to per-IP+username combination. Added allowlist for known corporate NAT ranges. Increased base limit from 10 to 30 per minute.",
        "duration_minutes": 40, "created_at": _ago(50),
        "tags": ["rate-limiting", "authentication", "false-positive", "nat"],
    },
    # === API-GATEWAY (5 incidents) ===
    {
        "service": "api-gateway", "severity": "P1",
        "title": "Nginx upstream timeout after backend scaling",
        "description": "api-gateway returning 502 Bad Gateway for 40% of requests after backend auto-scaling event. Nginx error logs showing 'upstream timed out (110: Connection timed out)'.",
        "root_cause": "Nginx upstream configuration was using static server list instead of DNS-based discovery. When Kubernetes scaled up new pods, Nginx didn't discover them. Existing pods were overloaded.",
        "resolution": "Switched Nginx upstream to use DNS resolver with 5s TTL. Added Kubernetes service discovery integration. Configured proper health checks for upstream servers.",
        "duration_minutes": 30, "created_at": _ago(25),
        "tags": ["nginx", "upstream", "scaling", "service-discovery", "502"],
    },
    {
        "service": "api-gateway", "severity": "P3",
        "title": "Request body size limit rejecting uploads",
        "description": "Users unable to upload profile images larger than 1MB. API returning 413 Request Entity Too Large. Issue only affected the new image upload endpoint.",
        "root_cause": "Default Nginx client_max_body_size was 1MB. The new image upload endpoint required up to 10MB but the location-specific override was missing from the config.",
        "resolution": "Added location-specific client_max_body_size 10m for the upload endpoint. Added config validation to CI pipeline to catch missing overrides.",
        "duration_minutes": 15, "created_at": _ago(55),
        "tags": ["nginx", "config", "upload", "body-size"],
    },
    {
        "service": "api-gateway", "severity": "P1",
        "title": "Routing rule conflict after config deployment",
        "description": "api-gateway routing 20% of production traffic to staging backend after config deployment. Users seeing test data mixed with production data.",
        "root_cause": "New routing rule for /api/v2/* was added above the existing /api/* catch-all, but it included a regex that also matched /api/v1/staging/* paths. The staging backend was receiving production traffic.",
        "resolution": "Fixed routing rule regex to be more specific. Added routing table integration tests. Implemented canary deployment for gateway config changes.",
        "duration_minutes": 20, "created_at": _ago(40),
        "tags": ["routing", "config", "deployment", "traffic-misdirection"],
    },
    {
        "service": "api-gateway", "severity": "P2",
        "title": "WebSocket upgrade failing after LB change",
        "description": "Real-time features (notifications, live updates) broken for all users. WebSocket connections failing with HTTP 400 during upgrade handshake.",
        "root_cause": "Load balancer health check was changed from TCP to HTTP. The HTTP health check was stripping the Upgrade and Connection headers required for WebSocket handshake.",
        "resolution": "Configured load balancer to preserve WebSocket headers. Added separate health check endpoint that doesn't interfere with WebSocket upgrades.",
        "duration_minutes": 45, "created_at": _ago(70),
        "tags": ["websocket", "load-balancer", "health-check", "headers"],
    },
    {
        "service": "api-gateway", "severity": "P2",
        "title": "TLS handshake failure with legacy clients",
        "description": "5% of mobile clients unable to connect after TLS config update. Error: 'SSL handshake failed'. Affected devices running Android 7 and iOS 11.",
        "root_cause": "TLS configuration was updated to require TLS 1.3 minimum. Legacy mobile clients only supported TLS 1.2. The change was made without checking client TLS version distribution.",
        "resolution": "Rolled back to TLS 1.2 minimum. Added TLS version metrics to track client distribution. Planned gradual deprecation with 6-month warning to affected users.",
        "duration_minutes": 25, "created_at": _ago(85),
        "tags": ["tls", "handshake", "compatibility", "mobile", "legacy"],
    },
    # === NOTIFICATION-SERVICE (4 incidents) ===
    {
        "service": "notification-service", "severity": "P2",
        "title": "SQS dead letter queue misconfiguration",
        "description": "notification-service SQS queue depth growing unbounded, reaching 50K messages. Notifications delayed by 4+ hours. Dead letter queue was empty despite known failures.",
        "root_cause": "Dead letter queue redrive policy maxReceiveCount was set to 1. Failed messages were immediately moved to DLQ but the DLQ had a retention period of 0 seconds, causing messages to be silently dropped.",
        "resolution": "Set DLQ retention to 14 days. Increased maxReceiveCount to 3. Added CloudWatch alarm for DLQ depth > 100 messages.",
        "duration_minutes": 180, "created_at": _ago(30),
        "tags": ["sqs", "dead-letter-queue", "queue", "message-loss"],
    },
    {
        "service": "notification-service", "severity": "P2",
        "title": "SendGrid rate limit exceeded",
        "description": "Email delivery failing with 429 Too Many Requests from SendGrid. Marketing blast of 500K emails triggered rate limiting that also blocked transactional emails.",
        "root_cause": "Marketing and transactional emails shared the same SendGrid sub-account with a combined rate limit of 1000 emails/minute. The marketing blast consumed the entire quota.",
        "resolution": "Separated marketing and transactional emails into different SendGrid sub-accounts. Added rate limiting on our side with priority queue (transactional > marketing).",
        "duration_minutes": 120, "created_at": _ago(65),
        "tags": ["email", "sendgrid", "rate-limit", "marketing"],
    },
    {
        "service": "notification-service", "severity": "P1",
        "title": "Apple push certificate revoked",
        "description": "iOS push notifications completely failing. APNs returning 403 Forbidden. Last successful push was 6 hours ago.",
        "root_cause": "Apple revoked the push notification certificate due to suspected compromise after the certificate private key was accidentally committed to a public GitHub repo.",
        "resolution": "Generated new push certificate in Apple Developer Portal. Rotated all secrets. Added git-secrets pre-commit hook to prevent future key leaks. Conducted security review.",
        "duration_minutes": 90, "created_at": _ago(110),
        "tags": ["push-notification", "apple", "certificate", "security"],
    },
    {
        "service": "notification-service", "severity": "P3",
        "title": "Template rendering OOM on large recipient list",
        "description": "notification-service pods OOM-killed when processing bulk notification to 100K recipients. Template engine was loading all recipient data into memory at once.",
        "root_cause": "Jinja2 template rendering loaded the entire recipient list into memory to personalize each notification. For 100K recipients with profile data, this consumed 4GB+ RAM.",
        "resolution": "Implemented streaming template rendering with batch processing of 1K recipients at a time. Added memory limit alerts and horizontal pod autoscaling.",
        "duration_minutes": 60, "created_at": _ago(140),
        "tags": ["oom", "memory", "template", "batch-processing"],
    },
    # === ORDER-SERVICE (3 more incidents, 1 pool-related already above) ===
    {
        "service": "order-service", "severity": "P1",
        "title": "Database deadlock on concurrent inventory updates",
        "description": "order-service returning 500 errors during flash sale. Database logs showing deadlock detected errors. Orders for popular items failing consistently.",
        "root_cause": "Concurrent orders for the same inventory item created a deadlock cycle. Transaction A locked row X then tried to lock row Y, while Transaction B locked Y then tried X.",
        "resolution": "Implemented optimistic locking with version column on inventory table. Added retry with jitter for deadlock errors. Reordered lock acquisition to be deterministic by item ID.",
        "duration_minutes": 35, "created_at": _ago(20),
        "tags": ["database", "deadlock", "concurrency", "inventory", "flash-sale"],
    },
    {
        "service": "order-service", "severity": "P2",
        "title": "Protobuf schema backward-incompatible change",
        "description": "order-service failing to deserialize messages from inventory-service. Error: 'unknown field number 15'. Started immediately after inventory-service deployment.",
        "root_cause": "inventory-service renamed a Protobuf field from 'quantity_available' to 'stock_count' and changed its field number from 7 to 15. This broke backward compatibility with older consumers.",
        "resolution": "Reverted the field rename. Added Protobuf backward compatibility lint check (buf lint) to CI pipeline. Documented field numbering policy in team wiki.",
        "duration_minutes": 40, "created_at": _ago(95),
        "tags": ["protobuf", "serialization", "backward-compatibility", "deployment"],
    },
    {
        "service": "order-service", "severity": "P2",
        "title": "Cache stampede on popular product page",
        "description": "order-service CPU spiking to 100% every 5 minutes. Database query load 10x normal. Product detail page for bestseller item timing out.",
        "root_cause": "Cache TTL for product details was 5 minutes. When the cache expired for a popular product (10K req/min), all requests simultaneously hit the database to regenerate the cache.",
        "resolution": "Implemented cache stampede protection with probabilistic early expiration (XFetch algorithm). Added lock-based cache regeneration so only one request rebuilds while others wait.",
        "duration_minutes": 50, "created_at": _ago(80),
        "tags": ["cache", "stampede", "thundering-herd", "cpu", "database"],
    },
    {
        "service": "order-service", "severity": "P1",
        "title": "Elasticsearch index corruption after node failure",
        "description": "order-service search for orders by customer returning incomplete results. Some orders missing from search results but visible in database. Started after an Elasticsearch node was terminated mid-merge.",
        "root_cause": "An Elasticsearch data node was terminated by the cloud autoscaler during an index segment merge operation. The partially-written segment files left the index in an inconsistent state. Shard recovery on the replacement node failed to detect the corruption.",
        "resolution": "Force-merged the corrupted index shards offline and restored from the previous snapshot. Enabled Elasticsearch index health checks in deployment pipeline. Configured autoscaler to respect Elasticsearch node decommission API.",
        "duration_minutes": 95, "created_at": _ago(115),
        "tags": ["elasticsearch", "index-corruption", "node-failure", "merge", "data-loss"],
    },
    # === SEARCH-SERVICE (4 incidents) ===
    {
        "service": "search-service", "severity": "P1",
        "title": "Elasticsearch OOM from unbounded aggregation",
        "description": "search-service Elasticsearch nodes crashing with OutOfMemoryError. Heap usage at 100%. Search functionality completely unavailable.",
        "root_cause": "A new analytics query used a terms aggregation on a high-cardinality field (user_id, 50M unique values) without a size limit. Elasticsearch tried to build buckets for all values in memory.",
        "resolution": "Added size limit to all terms aggregations (max 10K buckets). Implemented circuit breaker settings in Elasticsearch to prevent OOM. Added query complexity validation middleware.",
        "duration_minutes": 25, "created_at": _ago(15),
        "tags": ["elasticsearch", "oom", "aggregation", "memory", "query"],
    },
    {
        "service": "search-service", "severity": "P3",
        "title": "Search index replication lag",
        "description": "Users reporting stale search results after updating product listings. Updates visible in product page but not in search for up to 30 minutes.",
        "root_cause": "Elasticsearch index refresh interval was set to 30s but replication to secondary shards had a lag of up to 30 minutes due to slow network between availability zones.",
        "resolution": "Moved to synchronous replication for the product index. Added cross-AZ network bandwidth monitoring. Implemented read-after-write consistency for the updating user.",
        "duration_minutes": 10, "created_at": _ago(48),
        "tags": ["elasticsearch", "replication", "consistency", "stale-data"],
    },
    {
        "service": "search-service", "severity": "P2",
        "title": "Wildcard query CPU spike",
        "description": "search-service CPU at 95% sustained. Search latency p99 at 8s. Elasticsearch slow query log showing wildcard queries with 2-character prefixes.",
        "root_cause": "Fuzzy matching configuration allowed wildcard queries with very short prefixes (e.g., 'ab*'). These queries expanded to millions of terms, consuming excessive CPU for each request.",
        "resolution": "Set minimum prefix length for wildcard queries to 3 characters. Implemented query rewriting to use ngram index for short-prefix searches. Added query timeout of 5 seconds.",
        "duration_minutes": 70, "created_at": _ago(105),
        "tags": ["elasticsearch", "cpu", "wildcard", "query-performance"],
    },
    {
        "service": "search-service", "severity": "P1",
        "title": "LRU cache memory leak",
        "description": "search-service memory usage growing linearly over 48 hours until OOM kill. Restart temporarily fixes but memory growth resumes immediately.",
        "root_cause": "Custom LRU cache implementation had no max size configured. The eviction policy was based on TTL only (1 hour) but with 100K unique search queries per hour, the cache grew unbounded.",
        "resolution": "Added max_size parameter to LRU cache (10K entries). Switched to Python's functools.lru_cache with maxsize. Added memory usage metrics and alerting at 80% threshold.",
        "duration_minutes": 180, "created_at": _ago(135),
        "tags": ["memory-leak", "cache", "lru", "oom", "unbounded-growth"],
    },
    # === COMPLEX SCENARIO SUPPORT: Cascading DNS (2 incidents) ===
    {
        "service": "notification-service", "severity": "P1",
        "title": "Email delivery failures during DNS infrastructure maintenance",
        "description": "notification-service email delivery failed for 45 minutes. All outbound email connections timed out. Root cause was scheduled DNS infrastructure maintenance that wasn't communicated to the application team. CoreDNS pods were being rolled, causing intermittent resolution failures.",
        "root_cause": "Planned CoreDNS maintenance caused intermittent DNS resolution failures. Notification-service had no DNS fallback or local cache configured.",
        "resolution": "Waited for CoreDNS rollout to complete. Added dnsConfig with ndots:2 and a local dnsmasq sidecar to notification-service pods for DNS caching.",
        "duration_minutes": 45, "created_at": _ago(90),
        "tags": ["dns", "coredns", "email", "timeout", "infrastructure"],
    },
    {
        "service": "api-gateway", "severity": "P1",
        "title": "Intermittent 502 errors traced to DNS resolver saturation",
        "description": "api-gateway returned 502 for ~15% of requests over a 20-minute window. Backend services were healthy. Investigation revealed CoreDNS was saturated at 3,500 qps due to a misconfigured health check that resolved external hostnames every 100ms across 200 pods.",
        "root_cause": "Health check in user-service was resolving api.stripe.com every 100ms to verify external connectivity. With 200 replicas, this generated 2,000 DNS queries/s, saturating CoreDNS and causing resolution failures for all services.",
        "resolution": "Changed health check to use a cached DNS result. Added CoreDNS query rate monitoring with alerts at 1,000 qps. Implemented per-pod DNS caching.",
        "duration_minutes": 20, "created_at": _ago(150),
        "tags": ["dns", "coredns", "saturation", "health-check", "502"],
    },
    # === COMPLEX SCENARIO SUPPORT: Phantom latency (2 incidents) ===
    {
        "service": "payment-service", "severity": "P2",
        "title": "Gradual latency increase traced to Redis memory pressure",
        "description": "payment-service p99 latency increased from 180ms to 1,200ms over 6 hours. No errors were logged. Investigation revealed Redis cache hit rate dropped from 97% to 45% due to a background job in analytics-service writing large temporary results to Redis, triggering LRU evictions of payment-service session keys.",
        "root_cause": "Shared Redis instance reached maxmemory limit. analytics-service batch job cached 1.5GB of temporary aggregation results, evicting payment-service session data. No error was generated because LRU eviction is a normal Redis behavior.",
        "resolution": "Moved analytics-service to a dedicated Redis instance. Set per-key-prefix memory limits. Added Redis memory usage and eviction rate alerts.",
        "duration_minutes": 360, "created_at": _ago(60),
        "tags": ["redis", "cache-eviction", "latency", "memory-pressure", "shared-resource"],
    },
    {
        "service": "auth-service", "severity": "P2",
        "title": "Slow token validation caused by cache evictions",
        "description": "auth-service token validation latency increased 5x. JWT verification was falling back to database lookup on every request because cached public keys were being evicted from Redis.",
        "root_cause": "Redis maxmemory reached due to unbounded session storage growth. LRU eviction removed auth public key cache entries. Each cache miss required a 300ms database round-trip to fetch the public key.",
        "resolution": "Pinned auth public keys in Redis with PERSIST (no TTL, no eviction). Implemented local in-process key cache as L1 with Redis as L2.",
        "duration_minutes": 120, "created_at": _ago(180),
        "tags": ["redis", "cache-eviction", "jwt", "latency", "token-validation"],
    },
    # === COMPLEX SCENARIO SUPPORT: Time bomb / JWT rotation (2 incidents) ===
    {
        "service": "auth-service", "severity": "P1",
        "title": "Mass token invalidation after certificate rotation without grace period",
        "description": "auth-service began rejecting all requests with 401 Unauthorized immediately after a TLS certificate rotation. The new certificate was deployed but the token signing key was also rotated without a grace period, instantly invalidating all existing JWTs.",
        "root_cause": "JWT signing key rotation was tied to the TLS certificate rotation script. No grace period was configured. All existing tokens became invalid instantly, logging out 100% of active users.",
        "resolution": "Decoupled JWT key rotation from TLS cert rotation. Implemented a mandatory 4-hour grace period where both old and new keys are accepted. Added monitoring for grace period expiry to proactively notify teams.",
        "duration_minutes": 90, "created_at": _ago(120),
        "tags": ["jwt", "key-rotation", "grace-period", "token-invalidation", "certificate"],
    },
    {
        "service": "api-gateway", "severity": "P1",
        "title": "Mobile clients showing 403 after auth key rotation",
        "description": "After a planned auth key rotation with a 2-hour grace period, mobile clients on iOS and Android continued receiving 403 errors even after the grace period should have triggered automatic token refresh. Web clients were unaffected.",
        "root_cause": "Mobile SDK v2.x had a bug in the token refresh flow: on receiving a 403, it retried the same expired token instead of requesting a new one. Web SDK v3.x handled this correctly. The 403 loop caused the mobile app to send users to the login screen.",
        "resolution": "Pushed hotfix to mobile SDK v2.x fixing the 403 -> refresh flow. Extended grace period from 2 hours to 6 hours for future rotations. Added client-version-specific error tracking.",
        "duration_minutes": 150, "created_at": _ago(210),
        "tags": ["jwt", "key-rotation", "mobile", "403", "token-refresh", "sdk-bug"],
    },
]
# fmt: on


def get_runbook_for_incident(incident: dict) -> dict:
    """Generate a runbook dict matching the given incident."""
    title = incident["title"]
    service = incident["service"]

    # Map of incident titles to their runbooks
    RUNBOOKS = {
        "pg-driver connection pool leak": {
            "title": "Resolve pg-driver connection pool leak",
            "steps": [
                "Verify current pg-driver version: pip show pg-driver | grep Version",
                f"Check connection pool metrics in Datadog: search for metric 'db.pool.active_connections' on {service}",
                "Rollback pg-driver to last known good version: pip install pg-driver==4.1.9",
                f"Restart service pods: kubectl rollout restart deployment/{service}",
                "Monitor p99 latency for 10 minutes to confirm resolution",
            ],
            "commands": [
                "pip show pg-driver | grep Version",
                "pip install pg-driver==4.1.9",
                f"kubectl rollout restart deployment/{service}",
                f"kubectl get pods -l app={service} -w",
            ],
        },
        "Connection pool exhaustion under peak traffic": {
            "title": "Resolve connection pool exhaustion",
            "steps": [
                f"Check current pool size: kubectl exec deploy/{service} -- env | grep POOL",
                "Review connection metrics in Datadog for pool utilization",
                "Update pool configuration: set DB_POOL_SIZE=50 in ConfigMap",
                "Apply config and restart: kubectl rollout restart deployment",
                "Load test to verify pool can handle peak traffic",
            ],
            "commands": [
                f"kubectl exec deploy/{service} -- env | grep POOL",
                f"kubectl edit configmap {service}-config",
                f"kubectl rollout restart deployment/{service}",
            ],
        },
        "Cascading timeouts from DDL migration": {
            "title": "Resolve DDL migration cascading failure",
            "steps": [
                "Identify the blocking DDL statement: SELECT * FROM pg_locks WHERE NOT granted",
                "Kill the blocking migration if safe: SELECT pg_cancel_backend(pid)",
                "Verify all downstream services recover",
                "Reschedule migration using pt-online-schema-change during maintenance window",
            ],
            "commands": [
                "SELECT * FROM pg_locks WHERE NOT granted;",
                "SELECT pg_cancel_backend(<pid>);",
                "pt-online-schema-change --alter 'ADD INDEX idx_col (col)' D=mydb,t=mytable --execute",
            ],
        },
    }

    # For incidents not in the specific map, generate a generic runbook
    if title in RUNBOOKS:
        return RUNBOOKS[title]

    return {
        "title": f"Resolve: {title}",
        "steps": [
            f"Check {service} pod status: kubectl get pods -l app={service}",
            f"Review recent logs: kubectl logs -l app={service} --tail=100",
            f"Check {service} metrics in Datadog dashboard",
            f"Apply fix: {incident['resolution'][:80]}",
            "Monitor service health for 15 minutes post-fix",
        ],
        "commands": [
            f"kubectl get pods -l app={service}",
            f"kubectl logs -l app={service} --tail=100",
            f"kubectl rollout restart deployment/{service}",
        ],
    }
