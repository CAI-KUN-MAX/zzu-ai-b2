"""Safe TTL cleanup script for expired sessions, rate-limit buckets, expired interviews, and orphan temp uploads.

Defaults to --dry-run (read-only preview). Pass --apply to execute deletions.
"""
import argparse
import json
import sqlite3
import time
from pathlib import Path


def run_cleanup(data_dir: Path, interview_ttl_days: int, apply: bool) -> dict:
    db_path = data_dir / "app.db"
    now_ts = time.time()
    interview_cutoff = now_ts - interview_ttl_days * 86400
    rate_window_cutoff = int(now_ts // 60) - 5

    summary = {
        "data_dir": str(data_dir),
        "apply": apply,
        "orphan_tmp_files": 0,
        "expired_sessions": 0,
        "stale_rate_buckets": 0,
        "expired_interviews": 0,
    }

    # 1. Orphan .tmp files left by interrupted uploads (older than 1 hour)
    tmp_files = [
        p for p in data_dir.glob("*.tmp")
        if p.is_file() and (now_ts - p.stat().st_mtime) > 3600
    ]
    summary["orphan_tmp_files"] = len(tmp_files)
    if apply:
        for p in tmp_files:
            p.unlink(missing_ok=True)

    if not db_path.exists():
        return summary

    conn = sqlite3.connect(db_path, timeout=10)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "auth_sessions" in tables:
            summary["expired_sessions"] = conn.execute(
                "SELECT COUNT(*) FROM auth_sessions WHERE revoked=1 OR expires_at < ?",
                (now_ts,),
            ).fetchone()[0]
            if apply:
                conn.execute("DELETE FROM auth_sessions WHERE revoked=1 OR expires_at < ?", (now_ts,))
        if "auth_rate_limits" in tables:
            summary["stale_rate_buckets"] = conn.execute(
                "SELECT COUNT(*) FROM auth_rate_limits WHERE window < ?",
                (rate_window_cutoff,),
            ).fetchone()[0]
            if apply:
                conn.execute("DELETE FROM auth_rate_limits WHERE window < ?", (rate_window_cutoff,))
        if "interviews" in tables:
            summary["expired_interviews"] = conn.execute(
                "SELECT COUNT(*) FROM interviews WHERE expires_at < ?",
                (interview_cutoff,),
            ).fetchone()[0]
            if apply:
                conn.execute("DELETE FROM interviews WHERE expires_at < ?", (interview_cutoff,))
        if apply:
            conn.commit()
    finally:
        conn.close()
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    parser.add_argument("--interview-ttl-days", type=int, default=30)
    parser.add_argument("--apply", action="store_true", help="Actually delete expired records (default: dry-run)")
    args = parser.parse_args()
    print(json.dumps(run_cleanup(args.data_dir, args.interview_ttl_days, args.apply), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
