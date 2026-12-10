# build-replay.py
#
# Exports the practice day from Postgres into frontend/replay.json, which the website's
# live architecture page plays back: per device, one row per minute (heart rate, steps,
# temperature, audio frames), the conversations with their transcripts, and the report's
# link numbers. Needs the stack running with the practice day streamed.
# Usage: python scripts/build-replay.py
##

import json
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "frontend" / "replay.json"
DAY_START_MS = 1_773_471_600_000            # 2026-03-14 07:00 UTC, the practice day's first frame

MINUTES = f"""
SELECT json_agg(r ORDER BY device_id, minute) FROM (
  SELECT s.device_id, s.minute, s.hr, s.steps, s.temp, coalesce(a.audio, 0) AS audio FROM (
    SELECT device_id, (ts_ms - {DAY_START_MS}) / 60000 AS minute, round(avg(heart_rate)) AS hr,
           max(steps) AS steps, round(avg(temperature_c)::numeric, 1) AS temp
    FROM sensor_frames GROUP BY 1, 2) s
  LEFT JOIN (SELECT device_id, (ts_ms - {DAY_START_MS}) / 60000 AS minute, count(*) AS audio
             FROM audio_frames GROUP BY 1, 2) a USING (device_id, minute)) r"""

CONVERSATIONS = """
SELECT json_agg(c ORDER BY device_id, start_ms) FROM (
  SELECT DISTINCT ON (device_id, day, start_ms) device_id, start_ms, end_ms, transcript
  FROM conversations ORDER BY device_id, day, start_ms, end_ms DESC) c"""

REPORTS = "SELECT json_agg(json_build_object('device_id', device_id, 'report', body::json)) FROM reports"


def query(sql):
    """
    Helper method for running one query in the Postgres container.

    :param sql: A query returning one JSON value
    :return: The parsed JSON
    """
    result = subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "backend", "-d", "backend",
                             "-At", "-c", sql], cwd=REPO, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def main():
    """
    Main entry point: read the day, group it by device, write the file.
    """
    # read the day
    minutes, conversations, reports = query(MINUTES), query(CONVERSATIONS), query(REPORTS)

    # one entry per device
    devices = []
    for r in sorted(reports, key=lambda r: r["device_id"]):
        d, report = r["device_id"], r["report"]
        devices.append({
            "device_id": d,
            "minutes": [[m["minute"], m["hr"], m["steps"], m["temp"], m["audio"]] for m in minutes if m["device_id"] == d],
            "conversations": [[c["start_ms"] - DAY_START_MS, c["end_ms"] - DAY_START_MS, c["transcript"] or ""]
                              for c in conversations if c["device_id"] == d],
            "gaps": [g["start"][11:19] for g in report["link"]["gaps"]],
            "duplicates": report["link"].get("duplicates_dropped", 0),
            "corrupt": report["link"].get("corrupt_dropped", 0),
            "sensors": report["sensors"],
        })

    # write it
    OUT.write_text(json.dumps({"day": "2026-03-14", "start_ms": DAY_START_MS, "devices": devices},
                              separators=(",", ":")), encoding="utf-8", newline="\n")
    print(f"{OUT.relative_to(REPO)}: {OUT.stat().st_size // 1024} KB, "
          + ", ".join(f"device {d['device_id']}: {len(d['minutes'])} minutes, {len(d['conversations'])} conversations"
                      for d in devices))


if __name__ == "__main__":
    main()

### EOF
