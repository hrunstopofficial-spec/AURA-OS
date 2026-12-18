"""
AURA-OS Telegram Bridge -> Tea Kadai Bench Cloud YouTube Factory Controller.
Allows Mukil to add topics to the live Google Topic Sheet and trigger Cloud Short/Full Video runs directly from Telegram!
"""
import csv
import io
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

TOPIC_SHEET_ID = os.getenv("TOPIC_SHEET_ID", "1nlRuR9L1ObEJ_ZILzwfN5kkHSjvqlMfE2Y6V6Dd811I")
TOPIC_SHEET_URL = f"https://docs.google.com/spreadsheets/d/{TOPIC_SHEET_ID}/edit"
GH_OWNER = "Mukil630"
GH_REPO = "tea-kadai-bench-cloud-factory"
HEADERS = ["ID", "Type", "Style", "Topic", "Status", "YouTube_URL", "Video_ID", "Published_IST", "Notes"]


def _get_drive():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    raw = os.getenv("GOOGLE_DRIVE_TOKEN_JSON", "").strip()
    if raw:
        creds = Credentials.from_authorized_user_info(json.loads(raw))
    else:
        p = Path("/home/mukil/jarvis-core/storage/vault/google_drive_token.json")
        if not p.exists():
            return None
        creds = Credentials.from_authorized_user_file(str(p))
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return build("drive", "v3", credentials=creds)


def _read_rows():
    drive = _get_drive()
    if drive is None:
        return None
    data = drive.files().export(fileId=TOPIC_SHEET_ID, mimeType="text/csv").execute().decode("utf-8-sig")
    rows = []
    for row in csv.DictReader(io.StringIO(data)):
        clean = {h: (row.get(h) or "").strip() for h in HEADERS}
        if clean["Topic"] or clean["ID"]:
            rows.append(clean)
    return rows


def _write_rows(rows):
    from googleapiclient.http import MediaIoBaseUpload
    drive = _get_drive()
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=HEADERS)
    w.writeheader()
    for r in rows:
        w.writerow({h: r.get(h, "") for h in HEADERS})
    media = MediaIoBaseUpload(io.BytesIO(buf.getvalue().encode("utf-8")), mimetype="text/csv", resumable=False)
    drive.files().update(fileId=TOPIC_SHEET_ID, media_body=media).execute()


def add_topic_from_telegram(video_type: str, style: str, topic: str) -> str:
    topic = (topic or "").strip()
    if not topic:
        return f"Usage: /addshort <topic> or /addvideo <topic> or /add3d <topic>\nSheet: {TOPIC_SHEET_URL}"
    rows = _read_rows()
    if rows is None:
        return (
            "Cloud Drive token env missing on this node. Direct-ah Google Sheet-la add pannunga Boss:\n"
            f"{TOPIC_SHEET_URL}"
        )
    prefix = "S" if video_type == "SHORT" else "L"
    max_n = 0
    for r in rows:
        rid = r.get("ID", "")
        if rid.startswith(prefix) and rid[1:].isdigit():
            max_n = max(max_n, int(rid[1:]))
    new_id = f"{prefix}{max_n + 1:02d}"
    rows.append({
        "ID": new_id,
        "Type": video_type,
        "Style": style,
        "Topic": topic,
        "Status": "PENDING",
        "YouTube_URL": "",
        "Video_ID": "",
        "Published_IST": "",
        "Notes": "Added via AURA-OS Telegram",
    })
    _write_rows(rows)
    return (
        f"Topic Queued [{new_id}] ({video_type} | {style})!\n"
        f"Topic: {topic}\n"
        f"Schedule: {'8:00 AM IST' if video_type == 'SHORT' else '7:00 PM IST'}\n"
        f"Sheet: {TOPIC_SHEET_URL}"
    )


def get_queue_summary() -> str:
    rows = _read_rows()
    if rows is None:
        return f"Live Topic Sheet: {TOPIC_SHEET_URL}"
    shorts = [r for r in rows if r["Type"].upper() == "SHORT" and r["Status"].upper() == "PENDING"]
    longs = [r for r in rows if r["Type"].upper() == "LONG" and r["Status"].upper() == "PENDING"]
    done = [r for r in rows if r["Status"].upper() in ("PUBLISHED", "SCHEDULED")]

    lines = [
        "Tea Kadai Bench Cloud Factory Queue:",
        f"Published: {len(done)} | Pending Shorts: {len(shorts)} | Pending Full Videos: {len(longs)}",
        "",
        "Next 8:00 AM Shorts:",
    ]
    for r in shorts[:4]:
        lines.append(f"  - [{r['ID']}] ({r['Style']}) {r['Topic'][:60]}")
    lines.append("")
    lines.append("Next 7:00 PM Full Videos:")
    for r in longs[:4]:
        lines.append(f"  - [{r['ID']}] ({r['Style']}) {r['Topic'][:60]}")
    lines.append("")
    lines.append(f"Edit Sheet anytime: {TOPIC_SHEET_URL}")
    return "\n".join(lines)


def _get_github_token() -> str:
    for k in ("GITHUB_TOKEN", "GH_TOKEN", "YT_FACTORY_GITHUB_TOKEN"):
        v = os.getenv(k, "").strip()
        if v:
            return v
    return ""


def send_factory_telegram_alert(text: str) -> bool:
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "6233907249").strip()
    if not bot_token or not chat_id:
        return False
    try:
        payload = json.dumps({"chat_id": chat_id, "text": text[:3900], "disable_web_page_preview": False}).encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
        return True
    except Exception:
        return False


def trigger_cloud_workflow_checked(
    video_type: str,
    publish_now: bool = True,
    topic: str = "",
    style: str = "",
    force: bool = False,
) -> tuple[bool, str]:
    gh_tok = _get_github_token()
    if not gh_tok:
        return (
            False,
            f"GITHUB_TOKEN env missing on Render — could NOT trigger {video_type} workflow! "
            f"Add GITHUB_TOKEN in Render Dashboard -> Environment or run manually: https://github.com/{GH_OWNER}/{GH_REPO}/actions",
        )
    wf_file = "daily_short_8am.yml" if video_type.upper() == "SHORT" else "daily_long_7pm.yml"
    inputs = {"publish_now": bool(publish_now)}
    if topic:
        inputs["topic"] = topic
    if force:
        inputs["force"] = True
    payload = json.dumps({"ref": "main", "inputs": inputs}).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.github.com/repos/{GH_OWNER}/{GH_REPO}/actions/workflows/{wf_file}/dispatches",
        data=payload,
        headers={
            "Authorization": f"Bearer {gh_tok}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "AURA-OS-Telegram/2.0",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            st = r.status
        if 200 <= st < 300:
            return (
                True,
                f"Cloud Factory Triggered ({video_type}, HTTP {st})!\n"
                f"Actions URL: https://github.com/{GH_OWNER}/{GH_REPO}/actions\n"
                "Render mudinjadhum live YouTube link inga automatic-ah varum Boss!",
            )
        return False, f"Unexpected GitHub HTTP {st} while triggering {video_type}!"
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        return False, f"GitHub dispatch FAILED ({video_type}, HTTP {e.code}): {body}"
    except Exception as e:
        return False, f"GitHub dispatch ERROR ({video_type}): {e}"


def trigger_cloud_workflow(video_type: str, publish_now: bool = True, topic: str = "", style: str = "", force: bool = False) -> str:
    _, msg = trigger_cloud_workflow_checked(
        video_type=video_type,
        publish_now=publish_now,
        topic=topic,
        style=style,
        force=force,
    )
    return msg


def check_today_factory_watchdog(video_type: str) -> dict:
    """
    Pre-publish watchdog: checks GitHub Actions for today's IST run.
    If missing or failed, attempts auto-recovery trigger and sends urgent Telegram alert!
    """
    from datetime import datetime, timezone, timedelta

    ist = timezone(timedelta(hours=5, minutes=30))
    today_ist = datetime.now(ist).strftime("%Y-%m-%d")
    wf_file = "daily_short_8am.yml" if video_type.upper() == "SHORT" else "daily_long_7pm.yml"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "AURA-OS-Watchdog/2.0"}
    gh_tok = _get_github_token()
    if gh_tok:
        headers["Authorization"] = f"Bearer {gh_tok}"

    today_runs = []
    check_err = None
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{GH_OWNER}/{GH_REPO}/actions/workflows/{wf_file}/runs?per_page=5",
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            runs = json.loads(r.read().decode("utf-8")).get("workflow_runs", [])
        for run in runs:
            c_at = run.get("created_at", "")
            if c_at:
                dt_utc = datetime.fromisoformat(c_at.replace("Z", "+00:00"))
                if dt_utc.astimezone(ist).strftime("%Y-%m-%d") == today_ist:
                    today_runs.append(run)
    except Exception as e:
        check_err = str(e)

    # Check if any run today succeeded or is currently in_progress/queued
    healthy = [
        r for r in today_runs
        if r.get("status") in ("queued", "in_progress") or r.get("conclusion") == "success"
    ]
    if healthy:
        top = healthy[0]
        return {
            "ok": True,
            "status": "HEALTHY",
            "run_id": top.get("id"),
            "run_status": top.get("status"),
            "conclusion": top.get("conclusion"),
        }

    # Missing or failed today -> try automatic recovery trigger + alert Mukil on Telegram!
    rec_ok, rec_msg = trigger_cloud_workflow_checked(video_type, publish_now=False)
    reason = f"API check error: {check_err}" if check_err else (
        f"Today's run failed ({today_runs[0].get('conclusion')})" if today_runs else "NO GitHub Actions run started today!"
    )
    alert_txt = (
        f"WATCHDOG ALERT ({video_type} | {today_ist})!\n"
        f"Issue: {reason}\n"
        f"Auto-Recovery: {'TRIGGERED OK' if rec_ok else 'FAILED'}\n"
        f"Detail: {rec_msg}\n"
        f"Manual shortcut: /{'runshort' if video_type.upper() == 'SHORT' else 'runvideo'}"
    )
    send_factory_telegram_alert(alert_txt)
    return {
        "ok": rec_ok,
        "status": "RECOVERED" if rec_ok else "ALERTED_FAILED",
        "reason": reason,
        "detail": rec_msg,
    }
