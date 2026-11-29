import os
import sys
from unittest import mock

import pytest

# Ensure repository root is on sys.path so `import main` works in CI
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import main


@pytest.fixture
def client(tmp_path):
    with mock.patch.object(main, "MODE_FILE", str(tmp_path / "data" / "mode.json")):
        yield main.app.test_client()


def test_default_mode_is_bus(client):
    assert client.get("/mode").get_json() == {"mode": "bus"}


def test_form_shows_both_options(client):
    html = client.get("/").get_data(as_text=True)
    assert 'value="bus"' in html and 'value="tube"' in html
    assert "Update board" in html


def test_submitting_form_changes_mode_and_persists(client):
    resp = client.post("/", data={"mode": "tube"})
    assert resp.status_code == 302
    assert client.get("/mode").get_json() == {"mode": "tube"}
    assert os.path.exists(main.MODE_FILE)
    assert "Saved." in client.get(resp.headers["Location"]).get_data(as_text=True)


def test_invalid_mode_rejected(client):
    resp = client.post("/", data={"mode": "tram"})
    assert resp.status_code == 400
    assert client.get("/mode").get_json() == {"mode": "bus"}


def test_corrupt_mode_file_falls_back_to_bus(client):
    os.makedirs(os.path.dirname(main.MODE_FILE), exist_ok=True)
    with open(main.MODE_FILE, "w") as f:
        f.write("not json")
    assert client.get("/mode").get_json() == {"mode": "bus"}


def test_display_returns_data_for_current_mode(client):
    buses = [{"route": "57", "destination": "Clapham Park", "due_in_minutes": 2}]
    tube = [{"line": "Victoria", "status": "Good Service", "headline": "Good Service", "severity": 10, "reason": ""}]
    with mock.patch.object(main, "get_next_buses", return_value=buses), \
         mock.patch.object(main, "get_tube_status", return_value=tube):
        assert client.get("/display").get_json() == {"mode": "bus", "items": buses}
        client.post("/", data={"mode": "tube"})
        assert client.get("/display").get_json() == {"mode": "tube", "items": tube}
