"""Every page the app serves actually loads (catches wrong file paths after moving code)."""
from fastapi.testclient import TestClient

from server.main import app


def test_pages_load():
    with TestClient(app) as c:
        for path in ("/", "/talk", "/demo/bill", "/static/app.js", "/static/style.css", "/static/cats/cali-nap.svg"):
            r = c.get(path)
            assert r.status_code == 200, (path, r.status_code)
