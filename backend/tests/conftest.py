"""Test configuration: environment first, then imports."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("ECHO_ENV", "test")
os.environ.setdefault("ECHO_SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("ECHO_DATABASE_URL", "postgresql+psycopg://echo:echo@localhost:5432/echo")
os.environ.setdefault("ECHO_OPENAI_API_KEY", "")
