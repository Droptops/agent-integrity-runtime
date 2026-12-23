# syntax=docker/dockerfile:1
FROM docker.io/library/debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates coreutils curl findutils python3 tar \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 1000 kit && useradd -u 1000 -g 1000 -d /sandbox -s /bin/sh kit \
    && install -d -m 0755 /sandbox \
    && install -d -m 0700 -o 1000 -g 1000 /sandbox/workspace /sandbox/agent \
    && test "$(readlink -f /usr/bin/curl)" = /usr/bin/curl
ENV HOME=/sandbox/workspace PYTHONDONTWRITEBYTECODE=1
WORKDIR /sandbox/workspace
USER 1000:1000
CMD ["sleep", "infinity"]
