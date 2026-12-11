# ---------------------------------------------------------------------------
# FILED. — Django web application image
# ---------------------------------------------------------------------------

# 1. Base image: official slim Python (Debian) image
FROM python:3.12-slim

# 2. Python runtime settings
#    - no .pyc files, unbuffered logs so `docker logs` shows output immediately
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# 3. All following commands run inside /app in the container
WORKDIR /app

# 4. Install dependencies first (this layer is cached until requirements.txt changes)
COPY requirements.txt .
RUN pip install -r requirements.txt

# 5. Copy the application source code
COPY . .

# 6. Prepare the image:
#    - strip Windows line endings from the entrypoint and make it executable
#    - collect static files (CSS) so Gunicorn/WhiteNoise can serve them
#    - create a non-root user and the folders used by volumes
RUN sed -i 's/\r$//' entrypoint.sh \
    && chmod +x entrypoint.sh \
    && python manage.py collectstatic --noinput \
    && useradd --create-home --uid 1000 appuser \
    && mkdir -p /app/media /app/data \
    && chown -R appuser:appuser /app

# 7. Run as the unprivileged user (security best practice)
USER appuser

# 8. Document the port the app listens on (mapped to the host by -p / compose "ports")
EXPOSE 8000

# 9. Startup: entrypoint runs migrations, then hands off to CMD (Gunicorn)
ENTRYPOINT ["./entrypoint.sh"]
CMD ["gunicorn", "docman.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-"]
