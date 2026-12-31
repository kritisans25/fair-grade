FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    TMPDIR=/tmp \
    HOME=/tmp

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 \
        python-is-python3 \
        g++ \
        openjdk-17-jdk-headless \
    && rm -rf /var/lib/apt/lists/*
