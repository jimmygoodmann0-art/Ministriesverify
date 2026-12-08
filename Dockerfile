FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN chmod +x entrypoint.sh

# Build-time only: lets collectstatic import settings. Real values come from the environment at runtime.
RUN DJANGO_SECRET_KEY=build VERIFY_SIGNING_KEY=build DEBUG=1 DATABASE_URL=sqlite:////tmp/build.db \
    python manage.py collectstatic --noinput

# Runs as root on purpose: Render persistent disks are mounted root-owned and a non-root user cannot write to them.
EXPOSE 10000
ENTRYPOINT ["./entrypoint.sh"]
CMD ["sh", "-c", "gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-10000} --workers ${WEB_CONCURRENCY:-2} --timeout 60 --access-logfile -"]
