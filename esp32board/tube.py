"""Tube display: line statuses and the LED rule."""

from .settings import GOOD_SEVERITIES, LINES, load_settings
from .tfl import tfl_get

# ================= TUBE =================
def summarise_line_status(line):
    """Turn one TfL Line/Status entry into
    {line, colour, status, headline, severity, reason}.

    A line can report several statuses at once (e.g. "Minor Delays" and
    "Part Closure"). Descriptions are joined in TfL's order without
    duplicates; `headline`/`severity` are the worst (lowest) TfL
    statusSeverity, where 10 is "Good Service" and 20 is "Service Closed"
    (overnight).
    """
    line_id = line.get("id")
    name = line.get("name", line_id)
    statuses = line.get("lineStatuses") or []
    descriptions = []
    reasons = []
    for s in statuses:
        desc = s.get("statusSeverityDescription")
        if desc and desc not in descriptions:
            descriptions.append(desc)
        reason = _strip_line_prefix((s.get("reason") or "").strip(), name)
        if reason and reason not in reasons:
            reasons.append(reason)

    rated = [s for s in statuses if "statusSeverity" in s]
    worst = min(rated, key=lambda s: s["statusSeverity"]) if rated else None
    return {
        "line": name,
        "colour": LINES.get(line_id, (None, "#6A707C"))[1],
        "status": ", ".join(descriptions) or "Unknown",
        # Single worst status, short enough for a badge on the display.
        "headline": (worst or {}).get("statusSeverityDescription") or "Unknown",
        "severity": worst["statusSeverity"] if worst else None,
        "reason": " ".join(reasons),
    }


def _strip_line_prefix(reason, name):
    """TfL reasons start with e.g. "DISTRICT LINE: "; drop that."""
    prefix = f"{name} line:".lower()
    if isinstance(name, str) and reason.lower().startswith(prefix):
        return reason[len(prefix):].strip()
    return reason


def get_line_statuses(line_ids):
    """{line id: summary} for the given lines."""
    ids = sorted(set(line_ids))
    if not ids:
        return {}
    data = tfl_get(f"/Line/{','.join(ids)}/Status", ttl=60) or []
    return {l.get("id"): summarise_line_status(l) for l in data}


def _tube_line_ids(cfg):
    """The lines shown: the first one, or all three."""
    return cfg["lines"][:cfg["layout"]]


def tube_led_line(cfg):
    """With one line the LED follows it; with three, the chosen slot."""
    return cfg["lines"][0] if cfg["layout"] == 1 else cfg["lines"][cfg["led_slot"]]


def get_tube_status(settings=None):
    """Status of the shown lines, in order. One item means the board
    draws the single-line layout."""
    cfg = (settings or load_settings())["tube"]
    shown = _tube_line_ids(cfg)
    statuses = get_line_statuses(shown)
    return [statuses[l] for l in shown if l in statuses]


def tube_led(settings=None):
    """Green if the LED line is running normally, red if not, off if its
    status is unknown."""
    cfg = (settings or load_settings())["tube"]
    led_line = tube_led_line(cfg)
    status = get_line_statuses(_tube_line_ids(cfg)).get(led_line)
    if not status or status["severity"] is None:
        return "off"
    return "green" if status["severity"] in GOOD_SEVERITIES else "red"
