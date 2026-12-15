# Multi-stage shell-less runtime image for Forseti (API + bundled forseti-web SPA).
# Base digests refreshed 2026-12-08 (DOCKER-BUILD-001/002/003/006/010).

FROM python:3.13-alpine@sha256:758d04216452bb905dc25d2c34792b88c111eb4306b754a4cabb655293fca8a5 AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12.0@sha256:606e70c71c852d03f611b1e56a195d08648507018a7057fab82c4974c4eae105 /uv /uvx /usr/local/bin/

WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src/ ./src/
RUN uv sync --frozen --no-dev --no-editable --compile-bytecode \
    && rm -rf /usr/local/bin/uv \
        /usr/local/bin/uvx \
        /usr/local/bin/pip* \
        /usr/local/lib/python3.13/site-packages/pip* \
        /usr/local/lib/python3.13/ensurepip

# Assemble minimal shell-less Alpine 3.25 rootfs (no busybox, apk-tools, sqlite, or pip).
RUN mkdir -p /rootfs/etc/apk /rootfs/tmp /rootfs/app \
    && cp -a /etc/apk/repositories /etc/apk/keys /rootfs/etc/apk/ \
    && apk add --root=/rootfs --initdb --no-cache \
        alpine-baselayout-data=3.8.0-r0 \
        alpine-release=3.25.1-r0 \
        ca-certificates-bundle=20261020-r0 \
        gdbm=1.26-r0 \
        libbz2=1.0.8-r6 \
        libcrypto3=3.5.10-r0 \
        libffi=3.8.3-r0 \
        libgcc=15.2.0-r9 \
        libncursesw=6.6_p20261114-r0 \
        libpanelw=6.6_p20261114-r0 \
        libssl3=3.5.10-r0 \
        libstdc++=15.2.0-r9 \
        libuuid=2.42.4-r3 \
        musl=1.2.6-r7 \
        ncurses-terminfo-base=6.6_p20261114-r0 \
        readline=8.3.3-r1 \
        tzdata=2026f-r0 \
        xz-libs=5.8.5-r0 \
        zlib=1.4-r0 \
    && rm -rf /rootfs/etc/apk /rootfs/var/cache/apk \
    && printf 'root:x:0:0:root:/root:/sbin/nologin\nforseti:x:10001:10001:forseti:/app:/sbin/nologin\n' > /rootfs/etc/passwd \
    && printf 'root:!::0:::::\nforseti:!::0:::::\n' > /rootfs/etc/shadow \
    && chmod 0640 /rootfs/etc/shadow \
    && printf 'root:x:0:\nforseti:x:10001:\n' > /rootfs/etc/group \
    && cp -a /usr/local /rootfs/usr/local \
    && find /rootfs -xdev \( -perm -4000 -o -perm -2000 \) -type f -exec chmod a-s {} +

# Fetch and SHA-256-verify the pinned forseti-web SPA tarball from web.lock.
# Override locally via `--build-context web-assets=../forseti-web/dist`.
FROM python:3.13-alpine@sha256:758d04216452bb905dc25d2c34792b88c111eb4306b754a4cabb655293fca8a5 AS web-assets-fetch
WORKDIR /fetch
COPY web.lock ./
RUN python3 - <<'PY'
import hashlib, io, json, pathlib, re, tarfile, time, urllib.request

lock = json.loads(pathlib.Path("web.lock").read_text(encoding="utf-8"))
repo, tag, asset, expected = lock["repo"], lock["tag"], lock["asset"], lock["sha256"]
assert re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
assert re.fullmatch(r"[A-Za-z0-9_.-]+", tag)
assert re.fullmatch(r"[A-Za-z0-9_.-]+", asset)
url = f"https://github.com/{repo}/releases/download/{tag}/{asset}"
data = b""
for attempt in range(3):
    try:
        data = urllib.request.urlopen(url, timeout=60).read()
        break
    except Exception:
        if attempt == 2:
            raise
        time.sleep(2 ** attempt)
actual = hashlib.sha256(data).hexdigest()
assert actual == expected, f"sha256 mismatch: {actual} != {expected}"
dest = pathlib.Path("/web-assets").resolve()
dest.mkdir(parents=True, exist_ok=True)
tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
for member in tf.getmembers():
    tf.extract(member, dest, filter="data")
PY

FROM scratch AS web-assets
COPY --from=web-assets-fetch /web-assets/ /

FROM scratch

LABEL org.opencontainers.image.title="forseti" \
      org.opencontainers.image.description="Forseti engineering guardrails browser and OIDC deviation tracker" \
      org.opencontainers.image.source="https://github.com/pirlruc/forseti-api" \
      org.opencontainers.image.url="https://github.com/pirlruc/forseti-api" \
      org.opencontainers.image.documentation="https://github.com/pirlruc/forseti-api#readme" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.vendor="pirlruc"

COPY --from=builder /rootfs/etc /etc
COPY --from=builder /rootfs/lib /lib
COPY --from=builder /rootfs/usr /usr

WORKDIR /app
COPY --from=builder --chown=10001:10001 /app/.venv /app/.venv
COPY --chown=10001:10001 alembic.ini ./
COPY --chown=10001:10001 migrations/ ./migrations/
COPY --from=web-assets --chown=10001:10001 / /app/web/

ENV LANG=C.UTF-8 \
    PATH="/app/.venv/bin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FORSETI_WEB_ROOT="/app/web" \
    FORSETI_BIND_HOST="0.0.0.0" \
    FORSETI_BIND_PORT="8000"

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/healthz', timeout=3)"]

ENTRYPOINT ["/app/.venv/bin/forseti", "serve"]
