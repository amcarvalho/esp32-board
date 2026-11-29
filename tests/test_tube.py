import os
import sys
from unittest import mock

# Ensure repository root is on sys.path so `import main` works in CI
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import main
from main import summarise_line_status


def test_good_service():
    line = {
        "id": "northern",
        "name": "Northern",
        "lineStatuses": [{"statusSeverity": 10, "statusSeverityDescription": "Good Service"}],
    }
    assert summarise_line_status(line) == {
        "line": "Northern",
        "status": "Good Service",
        "headline": "Good Service",
        "severity": 10,
        "reason": "",
    }


def test_reason_line_prefix_is_stripped():
    line = {
        "id": "district",
        "name": "District",
        "lineStatuses": [{
            "statusSeverity": 5,
            "statusSeverityDescription": "Part Closure",
            "reason": "DISTRICT LINE: No service between Earl's Court and Wimbledon.",
        }],
    }
    assert summarise_line_status(line)["reason"] == "No service between Earl's Court and Wimbledon."


def test_multiple_statuses_take_worst_severity_and_dedupe():
    line = {
        "id": "district",
        "name": "District",
        "lineStatuses": [
            {"statusSeverity": 9, "statusSeverityDescription": "Minor Delays", "reason": "Signal failure."},
            {"statusSeverity": 5, "statusSeverityDescription": "Part Closure", "reason": "Engineering works."},
            {"statusSeverity": 9, "statusSeverityDescription": "Minor Delays", "reason": "Signal failure."},
        ],
    }
    result = summarise_line_status(line)
    assert result["status"] == "Minor Delays, Part Closure"
    assert result["headline"] == "Part Closure"
    assert result["severity"] == 5
    assert result["reason"] == "Signal failure. Engineering works."


def test_no_statuses():
    result = summarise_line_status({"id": "victoria", "name": "Victoria", "lineStatuses": []})
    assert result["status"] == "Unknown"
    assert result["severity"] is None


def test_endpoint_keeps_configured_order():
    tfl_reply = [
        {"id": "district", "name": "District", "lineStatuses": [{"statusSeverity": 10, "statusSeverityDescription": "Good Service"}]},
        {"id": "northern", "name": "Northern", "lineStatuses": [{"statusSeverity": 10, "statusSeverityDescription": "Good Service"}]},
        {"id": "victoria", "name": "Victoria", "lineStatuses": [{"statusSeverity": 10, "statusSeverityDescription": "Good Service"}]},
    ]
    fake = mock.Mock()
    fake.json.return_value = tfl_reply
    fake.raise_for_status.return_value = None

    main._TUBE_CACHE.update(timestamp=0, data=[])
    with mock.patch.object(main, "TUBE_LINES", ["northern", "victoria", "district"]), \
         mock.patch.object(main.requests, "get", return_value=fake):
        resp = main.app.test_client().get("/tube")

    assert resp.status_code == 200
    assert [l["line"] for l in resp.get_json()] == ["Northern", "Victoria", "District"]
