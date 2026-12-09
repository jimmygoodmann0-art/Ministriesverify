"""Entry point for cPanel-style hosts that offer "Setup Python App" (Phusion Passenger).
Only usable if the host also gives you a PostgreSQL database; MySQL/MariaDB is NOT supported by this project.
Docker on a VPS (see DEPLOY.md) is the recommended way."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from config.wsgi import application  # noqa: E402,F401
