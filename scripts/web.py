"""Serve the built workspace and API from the same origin."""
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from servicepilot.main import app

dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
app.mount("/", StaticFiles(directory=dist, html=True), name="workbench")
