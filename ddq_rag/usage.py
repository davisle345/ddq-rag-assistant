"""A small SQLite log of what was asked and how it was answered, for a usage report and for finding gaps."""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
    id          INTEGER PRIMARY KEY,
    at          TEXT NOT NULL,
    channel     TEXT NOT NULL,          -- 'chat' or 'scanner'
    document    TEXT,                   -- file name, for scanner runs
    user        TEXT,                   -- signed-in email passed on by the sign-in proxy; empty when run locally
    question    TEXT NOT NULL,
    status      TEXT NOT NULL,          -- reused / written / not_found, or the scanner item status
    confidence  TEXT,
    match       REAL
);
"""

REPORT = {
    "Answers by channel and status": """
        SELECT channel, status, COUNT(*) AS answers FROM answers GROUP BY channel, status ORDER BY channel, answers DESC""",
    "Questions the library could not answer (add these next)": """
        SELECT question, COUNT(*) AS times FROM answers WHERE status IN ('not_found', 'missing')
        GROUP BY question ORDER BY times DESC LIMIT 15""",
    "Documents processed": """
        SELECT document, MIN(at) AS at, COUNT(*) AS questions, SUM(status = 'answered') AS answered
        FROM answers WHERE channel = 'scanner' GROUP BY document ORDER BY at DESC LIMIT 15""",
}


class UsageLog:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(path), check_same_thread=False)
        self._con.executescript(_SCHEMA)
        self._lock = threading.Lock()

    def record(self, channel: str, question: str, status: str, confidence: str = "", match: float | None = None,
               document: str = "", user: str = "") -> None:
        with self._lock, self._con:
            self._con.execute(
                "INSERT INTO answers (at, channel, document, user, question, status, confidence, match) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (datetime.now().isoformat(timespec="seconds"), channel, document, user, question, status, confidence, match))

    def report(self) -> str:
        lines = []
        for title, sql in REPORT.items():
            cursor = self._con.execute(sql)
            names = [d[0] for d in cursor.description]
            rows = cursor.fetchall()
            lines.append(f"\n== {title}")
            lines.append("  " + " | ".join(names))
            lines.extend("  " + " | ".join("" if v is None else str(v) for v in row) for row in rows)
            if not rows:
                lines.append("  (nothing yet)")
        return "\n".join(lines)


if __name__ == "__main__":
    from ddq_rag.config import settings
    print(UsageLog(settings.usage_db).report())
