FROM rust:1.83-slim-bookworm AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends pkg-config ca-certificates && rm -rf /var/lib/apt/lists/*

COPY db/migrations ./db/migrations
COPY apps/solver ./apps/solver

WORKDIR /build/apps/solver
ARG CARGO_BUILD_JOBS=0
RUN if [ "$CARGO_BUILD_JOBS" -gt 0 ] 2>/dev/null; then \
      cargo build --release --bin solver -j "$CARGO_BUILD_JOBS"; \
    else \
      cargo build --release --bin solver; \
    fi

FROM debian:bookworm-slim AS runtime

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 10001 solver

WORKDIR /app
COPY --from=builder /build/apps/solver/target/release/solver /usr/local/bin/solver
COPY assets ./assets

USER solver
EXPOSE 8080
ENV HOST=0.0.0.0 PORT=8080 ASSETS_DIR=/app/assets

ENTRYPOINT ["/usr/local/bin/solver", "serve"]
