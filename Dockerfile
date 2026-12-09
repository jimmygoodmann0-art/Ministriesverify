FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends gosu \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN chmod +x entrypoint.sh scripts/*.sh 2>/dev/null || true

# Build-time only: lets collectstatic import settings. Real values come from the environment at runtime.
RUN DJANGO_SECRET_KEY=build VERIFY_SIGNING_KEY=build DEBUG=1 DATABASE_URL=sqlite:////tmp/build.db \
    python manage.py collectstatic --noinput \
    && chown -R app:app /app

# The entrypoint starts as root only to fix ownership of the media folder / mounted disk,
# then re-runs itself as the unprivileged "app" user.
EXPOSE 10000
ENTRYPOINT ["./entrypoint.sh"]
CMD ["sh", "-c", "gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-10000} --workers ${WEB_CONCURRENCY:-2} --timeout 60 --access-logfile -"]
