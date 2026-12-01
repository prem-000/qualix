# QAG Ephemeral Execution Sandbox Image (qag-sandbox:latest)
# Satisfies Phase 4 P4-01 / Permission Gate 4 controls:
#   - Non-root execution user (UID/GID 10001)
#   - Compatible with read-only rootfs (--read-only) + tmpfs /tmp
#   - Minimal workspace mount (/workspace) and controlled artifact output (/artifacts)
#   - No network tools, no sudo/setuid binaries, no baked-in secrets

FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    TMPDIR=/tmp \
    PIP_NO_CACHE_DIR=1

# Install minimal runtime tools (pytest) and clean apt metadata; remove setuid/setgid bits
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
    && pip install --no-cache-dir pytest==8.3.4 \
    && find / -xdev -perm /6000 -type f -exec chmod a-s {} + 2>/dev/null || true \
    && rm -rf /var/lib/apt/lists/*

# Create unprivileged fixed-UID sandbox user and required mount points
RUN groupadd --gid 10001 qag \
    && useradd --uid 10001 --gid 10001 --shell /usr/sbin/nologin --no-create-home qag \
    && mkdir -p /workspace /artifacts /tmp \
    && chown 10001:10001 /workspace /artifacts /tmp

WORKDIR /workspace
USER 10001:10001

ENTRYPOINT ["/bin/sh", "-c"]
CMD ["echo qag-sandbox ready"]
