import json
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "verification_history.db"


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
  rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
  return any(r[1] == column for r in rows)


def init_db(db_path: Path = DB_PATH) -> None:
  """Creates or migrates verification_runs with per-session isolation."""
  with sqlite3.connect(db_path) as conn:
    conn.execute("""
            CREATE TABLE IF NOT EXISTS verification_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL DEFAULT 'default',
                project_name TEXT NOT NULL,
                overall_status TEXT NOT NULL,
                test_status TEXT NOT NULL,
                runtime_status TEXT NOT NULL,
                issues_count INTEGER NOT NULL,
                files_scanned TEXT NOT NULL,
                report_json TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """)
    if not _has_column(conn, "verification_runs", "session_id"):
      conn.execute(
          "ALTER TABLE verification_runs ADD COLUMN session_id TEXT NOT NULL"
          " DEFAULT 'default'"
      )
    conn.commit()


def _sanitize_report_for_storage(report: dict) -> dict:
  """Strips raw execution stderr and generated code from stored history."""
  clean = dict(report)
  clean.pop("generated_pytest_code", None)
  runtime = dict(clean.get("runtime_check") or {})
  runtime.pop("stderr", None)
  runtime.pop("stdout", None)
  clean["runtime_check"] = runtime
  return clean


def save_verification_run(
    report: dict, session_id: str = "default", db_path: Path = DB_PATH
) -> int:
  """Saves a verification report scoped to session_id and returns row ID."""
  init_db(db_path)
  safe_session = (session_id or "default").strip() or "default"
  project_name = str(report.get("project_name", "unknown"))
  overall_status = str(report.get("overall_status", "UNKNOWN"))
  test_status = str(report.get("automated_tests", {}).get("status", "UNKNOWN"))
  runtime_status = str(report.get("runtime_check", {}).get("status", "UNKNOWN"))
  issues_count = len(report.get("code_issues", []))
  files_scanned = ", ".join(report.get("files_scanned", []))
  report_json = json.dumps(_sanitize_report_for_storage(report))

  with sqlite3.connect(db_path) as conn:
    cur = conn.execute(
        """
            INSERT INTO verification_runs (
                session_id,
                project_name,
                overall_status,
                test_status,
                runtime_status,
                issues_count,
                files_scanned,
                report_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
        (
            safe_session,
            project_name,
            overall_status,
            test_status,
            runtime_status,
            issues_count,
            files_scanned,
            report_json,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_recent_runs(
    session_id: str, limit: int = 15, db_path: Path = DB_PATH
) -> list[dict]:
  """Returns recent verification runs belonging only to session_id."""
  init_db(db_path)
  safe_session = (session_id or "default").strip() or "default"
  with sqlite3.connect(db_path) as conn:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
            SELECT
                id,
                project_name,
                overall_status,
                test_status,
                runtime_status,
                issues_count,
                files_scanned,
                created_at
            FROM verification_runs
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
        (safe_session, limit),
    ).fetchall()
  return [dict(row) for row in rows]


def get_run_report(
    run_id: int, session_id: str, db_path: Path = DB_PATH
) -> dict | None:
  """Loads a saved report only if it belongs to session_id."""
  init_db(db_path)
  safe_session = (session_id or "default").strip() or "default"
  with sqlite3.connect(db_path) as conn:
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
            SELECT report_json, created_at
            FROM verification_runs
            WHERE id = ? AND session_id = ?
            """,
        (run_id, safe_session),
    ).fetchone()
  if not row:
    return None
  report = json.loads(row["report_json"])
  report["run_id"] = run_id
  report["created_at"] = row["created_at"]
  return report