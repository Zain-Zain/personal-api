"""Quick checks. Run with: python test_app.py"""

import json
import os
import tempfile

os.environ["TELEMETRY_DATA"] = tempfile.mkdtemp()  # never touch real data
os.environ["DATA_TOKEN"] = "test-token"
os.environ.pop("TELEMETRY_DEMO", None)

from datetime import date, datetime, timedelta, timezone

import httpx
from fastapi.testclient import TestClient

import callouts
import db
import mock
import stats
import sync
from app import app, source_status
from sources import claude_code, github, lastfm, screen_time, whoop

client = TestClient(app, base_url="http://127.0.0.1")


def metric(day, name, value, label=""):
    return {"day": day, "name": name, "value": value, "label": label}


def test_history_is_safe():
    with db.connect() as conn:
        db.save(conn, "whoop", [metric("2026-01-01", "steps", 100)])
        db.save(conn, "whoop", [metric("2026-01-01", "steps", None)])  # a gap doesn't wipe it
        assert stats.daily(conn, "2026-01-01")["steps"] == {"2026-01-01": 100}
        db.save(conn, "whoop", [metric("2026-01-01", "steps", 150)])  # a newer number updates it
        assert stats.daily(conn, "2026-01-01")["steps"] == {"2026-01-01": 150}

    try:  # one bad row means nothing from the batch is saved
        with db.connect() as conn:
            db.save(conn, "whoop", [metric("2026-01-02", "steps", 5), metric("yesterday", "steps", 5)])
        raise AssertionError("bad date accepted")
    except ValueError:
        pass
    with db.connect() as conn:
        assert "2026-01-02" not in stats.daily(conn, "2026-01-01")["steps"]


def test_commits_counted_once():
    commit = {"sha": "abc", "parents": [1], "commit": {"author": {"date": "2026-02-01T12:00:00Z"}, "message": "x\n\ny"}}
    merge = {**commit, "sha": "def", "parents": [1, 2]}
    with db.connect() as conn:
        db.save(conn, "github", events=github.convert("me/repo", [commit, merge]))
        db.save(conn, "github", events=github.convert("me/fork", [commit]))
        assert stats.daily(conn, "2026-02-01")["commits"] == {"2026-02-01": 1}


def test_claude_code():
    def line(uuid, time, content=(), kind="assistant"):
        return json.dumps({"type": kind, "uuid": uuid, "timestamp": f"2026-03-01T12:{time}:00Z",
                           "sessionId": "s1", "cwd": "/x/proj/.claude/worktrees/w", "message": {"content": list(content)}})

    def tool(id, name, **tool_input):
        return {"type": "tool_use", "id": id, "name": name, "input": tool_input}

    lines = [
        line("a", "00", [tool("1", "Edit", file_path="/x/a.py"),
                         tool("2", "Bash", command="git add . && git commit -m hi")]),
        line("b", "03", [tool("3", "Bash", command="git commit -m refused"), tool("4", "Bash", command="echo git commit")]),
        line("c", "04", [{"type": "tool_result", "tool_use_id": "3", "is_error": True}], kind="user"),
        line("d", "40", [{"type": "text", "text": "thanks"}], kind="user"),  # 36 minutes later: not counted as time spent
        "half a line {",
    ]
    events = claude_code.convert(lines)
    assert events[0]["title"] == "proj"
    with db.connect() as conn:
        db.save(conn, "claude_code", events=events)
        db.save(conn, "claude_code", events=events)  # a copied history isn't counted twice
        series = stats.daily(conn, "2026-03-01")
    day = lambda name: series[name]["2026-03-01"]
    assert (day("claude_prompts"), day("claude_sessions"), day("claude_minutes")) == (1, 1, 4)
    assert (day("claude_files"), day("claude_commits")) == (1, 1)


def test_whoop_days():
    # Fell asleep 11pm on the 1st, woke on the 2nd: all of it belongs to the 2nd.
    cycle = {"id": 1, "start": "2026-04-01T23:00:00Z", "timezone_offset": "+00:00", "step_count": 900, "score": None}
    sleep = {"id": "s", "end": "2026-04-02T07:00:00Z", "timezone_offset": "+00:00", "nap": False, "score": {
        "stage_summary": {"total_slow_wave_sleep_time_milli": 3600000, "total_rem_sleep_time_milli": 3600000,
                          "total_light_sleep_time_milli": 7200000, "total_awake_time_milli": 0}}}
    recovery = {"cycle_id": 1, "sleep_id": "s", "score": {"recovery_score": 70}}
    metrics, _ = whoop.convert([cycle], [recovery], [sleep], [])
    found = {m["name"]: (m["day"], m["value"]) for m in metrics}
    assert found["steps"] == ("2026-04-02", 900)
    assert found["sleep_hours"] == ("2026-04-02", 4)
    assert found["recovery"] == ("2026-04-02", 70)


def test_whoop_split_sleep_adds_up():
    def sleep(id, light_hours, performance):
        return {"id": id, "end": "2026-04-05T07:00:00Z", "nap": False, "score": {
            "sleep_performance_percentage": performance, "stage_summary": {
                "total_slow_wave_sleep_time_milli": 0, "total_rem_sleep_time_milli": 0,
                "total_light_sleep_time_milli": light_hours * 3600000, "total_awake_time_milli": 0}}}
    metrics, _ = whoop.convert([], [], [sleep("long", 5, 80), sleep("short", 2, 30)], [])
    found = {m["name"]: m["value"] for m in metrics}
    assert (found["sleep_hours"], found["sleep_performance"]) == (7, 80)


def test_github_skips_blocked_repo():
    def answer(request):
        return httpx.Response(403, request=request)
    with httpx.Client(transport=httpx.MockTransport(answer)) as fake:
        assert list(github.pages(fake, "https://x.test/commits", {}, skip=(403,))) == []


def test_lastfm_skips_now_playing():
    track = {"artist": {"#text": "A"}, "album": {"#text": "B"}, "name": "C"}
    assert len(lastfm.convert([track, {**track, "date": {"uts": "1700000000"}}])) == 1


def test_steam_difference_and_screen_total():
    with db.connect() as conn:
        db.save(conn, "steam", [metric("2026-05-01", "total_minutes", 100, "G"),
                                metric("2026-05-02", "total_minutes", 130, "G")])
        assert stats.daily(conn, "2026-05-02")["gaming_minutes"] == {"2026-05-02": 30}

    screen_time.csv_file().write_text("day,app,minutes\n2026-05-01,Instagram,40\n2026-05-01,Total,200\n")
    sync.run("screen_time")
    with db.connect() as conn:
        series = stats.daily(conn, "2026-05-01")
    assert series["screen_minutes"]["2026-05-01"] == 200 and series["social_minutes"]["2026-05-01"] == 40

    # Fixing a typo in the file replaces that day instead of leaving the old row behind.
    screen_time.csv_file().write_text("day,app,minutes\n2026-05-01,Maps,10\n")
    sync.run("screen_time")
    with db.connect() as conn:
        assert stats.daily(conn, "2026-05-01")["screen_minutes"]["2026-05-01"] == 10


def test_callouts():
    today = date(2026, 7, 10)
    week = {f"2026-07-0{n}": 100 for n in range(1, 9)}
    series = {"recovery": {"2026-07-10": 32}, "sleep_hours": {"2026-07-01": 4},  # too old to mention
              "steps": {"2026-07-09": 100},  # not today's steps
              "screen_minutes": {**week, "2026-07-09": 200},
              "gaming_minutes": {**week, "2026-07-10": 110}}  # only a bit above average
    notes = callouts.for_numbers(series, today)
    assert sorted(notes) == ["recovery", "screen_minutes"]
    assert notes["recovery"] == {"tone": "critical", "text": "Low recovery — take it easy today."}
    assert callouts.for_numbers({"screen_minutes": {"2026-07-10": 900}}, today) == {}  # no history to compare


def test_source_status():
    now = datetime.now(timezone.utc)
    assert source_status(False, None, False) == "Not connected"
    assert source_status(True, now.isoformat(), False) == "Works"
    assert source_status(True, (now - timedelta(days=3)).isoformat(), False) == "Update"
    assert source_status(True, now.isoformat(), True) == "Update"
    assert source_status(True, None, False) == "Update"


def test_errors_hide_keys():
    request = httpx.Request("GET", "https://example.test/?api_key=SECRET")
    error = httpx.HTTPStatusError("SECRET", request=request, response=httpx.Response(403, request=request))
    assert "SECRET" not in sync.safe_error(error)
    assert "SECRET" not in sync.safe_error(httpx.ConnectError("SECRET"))


def test_api():
    body = {"source": "screen_time", "metrics": [metric("2026-06-01", "app_minutes", 5, "Maps")]}
    good = {"Authorization": "Bearer test-token"}
    assert client.post("/api/data", json=body).status_code == 401
    assert client.post("/api/data", json=body, headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.post("/api/data", json=body, headers=good).json() == {"saved": 1}
    assert client.post("/api/data", json={**body, "source": "Bad Name"}, headers=good).status_code == 422
    assert client.get("/api/summary", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/api/history?days=0").status_code == 422


def test_every_endpoint_with_mock_data():
    mock.generate()  # switches to mock.db
    for path in ["/", "/api/summary", "/api/history", "/api/whoop", "/api/screen-time", "/api/music",
                 "/api/github", "/api/claude-code", "/api/steam", "/api/integrations"]:
        assert client.get(path).status_code == 200, path
    series = client.get("/api/history").json()["series"]
    assert len(series["steps"]) == 30 and series["gaming_minutes"]
    assert {s["status"] for s in client.get("/api/integrations").json()} <= {"Works", "Update", "Not connected"}
    assert client.post("/api/data", headers={"Authorization": "Bearer test-token"}, json={
        "source": "x", "metrics": [metric("2026-06-01", "a", 1)]}).status_code == 409
    os.environ.pop("TELEMETRY_DEMO")


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
