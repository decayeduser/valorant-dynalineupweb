use axum::body::Body;
use axum::extract::{ConnectInfo, State};
use axum::http::{HeaderValue, Request, StatusCode};
use axum::middleware::Next;
use axum::response::{IntoResponse, Response};
use axum::Json;
use dashmap::DashMap;
use serde_json::json;
use std::net::{IpAddr, Ipv4Addr, SocketAddr};
use std::sync::Arc;
use std::time::Instant;

#[derive(Debug, Clone)]
struct Bucket {
    tokens: f64,
    last_refill: Instant,
}

#[derive(Clone)]
pub struct IpRateLimiter {
    rps: f64,
    burst: f64,
    buckets: Arc<DashMap<IpAddr, Bucket>>,
}

impl IpRateLimiter {
    pub fn new(rps: f64, burst: f64) -> Self {
        Self {
            rps: rps.max(0.5),
            burst: burst.max(1.0),
            buckets: Arc::new(DashMap::new()),
        }
    }

    pub fn check(&self, ip: IpAddr) -> (bool, u32) {
        let now = Instant::now();
        // Opportunistic cap against unbounded map growth under bot floods
        if self.buckets.len() > 50_000 {
            self.buckets
                .retain(|_, b| now.duration_since(b.last_refill).as_secs() < 180);
        }

        let mut entry = self.buckets.entry(ip).or_insert_with(|| Bucket {
            tokens: self.burst,
            last_refill: now,
        });

        let elapsed = now.duration_since(entry.last_refill).as_secs_f64();
        entry.tokens = (entry.tokens + elapsed * self.rps).min(self.burst);
        entry.last_refill = now;

        if entry.tokens >= 1.0 {
            entry.tokens -= 1.0;
            (true, entry.tokens.floor() as u32)
        } else {
            (false, 0)
        }
    }
}

fn extract_client_ip(req: &Request<Body>) -> IpAddr {
    if let Some(val) = req.headers().get("x-forwarded-for").and_then(|v| v.to_str().ok()) {
        if let Some(first) = val.split(',').next().and_then(|s| s.trim().parse::<IpAddr>().ok()) {
            return first;
        }
    }
    if let Some(val) = req.headers().get("x-real-ip").and_then(|v| v.to_str().ok()) {
        if let Ok(ip) = val.trim().parse::<IpAddr>() {
            return ip;
        }
    }
    if let Some(ConnectInfo(addr)) = req.extensions().get::<ConnectInfo<SocketAddr>>() {
        return addr.ip();
    }
    IpAddr::V4(Ipv4Addr::LOCALHOST)
}

pub async fn rate_limit_middleware(
    State(limiter): State<IpRateLimiter>,
    req: Request<Body>,
    next: Next,
) -> Response {
    let path = req.uri().path();
    // Skip static asset downloads and health probes
    if path.starts_with("/assets/") || path == "/healthz" {
        return next.run(req).await;
    }

    let ip = extract_client_ip(&req);
    let (allowed, remaining) = limiter.check(ip);

    if !allowed {
        return (
            StatusCode::TOO_MANY_REQUESTS,
            Json(json!({
                "error": "rate_limit_exceeded",
                "message": "Too many solver requests from your IP. Please slow down briefly."
            })),
        )
            .into_response();
    }

    let mut resp = next.run(req).await;
    if let Ok(v) = HeaderValue::from_str(&(limiter.burst as u32).to_string()) {
        resp.headers_mut().insert("x-ratelimit-limit", v);
    }
    if let Ok(v) = HeaderValue::from_str(&remaining.to_string()) {
        resp.headers_mut().insert("x-ratelimit-remaining", v);
    }
    resp
}
