"""One Bad Digit | Run one step of the five-page fictional invoice review.

The only durable state is in the workspace. No database or payment interface.
All money inside the checker is integer cents. This reader knows one layout.
"""
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import sys


class Hold(ValueError):
    """Stop without returning a batch total."""


def require(ok, message):
    if not ok:
        raise Hold(message)


def encoded(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def cents(s):
    if type(s) is not str or not re.fullmatch(r"(0|[1-9][0-9]{0,6})\.[0-9]{2}", s):
        raise Hold("Use dollars and exactly two cents digits, for example 12.30.")
    return int(s.replace(".", ""))


def read_page(doc):
    """Extract fixed cells from word boxes, independent of OCR line numbering."""
    rows = list(csv.DictReader(doc["tsv"], delimiter="\t", quoting=csv.QUOTE_NONE))
    pages = [r for r in rows if r["level"] == "1"]
    require(len(pages) == 1 and (pages[0]["width"], pages[0]["height"]) == ("1224", "1584"),
            "Unexpected page dimensions. Rescan this page.")
    words = []
    for r in rows:
        if r["level"] == "5" and r["text"].strip():
            cx = int(r["left"]) + int(r["width"]) / 2
            cy = int(r["top"]) + int(r["height"]) / 2
            words.append((cx, cy, r["text"].strip(), r["conf"]))

    def cell(x1, x2, y1, y2, *, many=False, score=False):
        hits = sorted(w for w in words if x1 <= w[0] < x2 and y1 <= w[1] < y2)
        if not hits or (not many and len(hits) != 1):
            return None
        if score:
            return hits[0][3]
        return " ".join(w[2] for w in hits)

    lines = []
    for top in (666, 775):
        lines.append({
            "item": cell(40, 495, top, top + 94, many=True),
            "qty": cell(510, 701, top, top + 94),
            "unit": cell(724, 936, top, top + 94),
            "line": cell(966, 1160, top, top + 94),
        })
    return {
        "invoice": cell(853, 1160, 375, 475),
        "supplier": cell(40, 1100, 262, 366, many=True),
        "lines": lines,
        "discount": cell(925, 1160, 940, 1032),
        "read": cell(866, 1168, 1110, 1245),
        "score": cell(866, 1168, 1110, 1245, score=True),
        "image_sha256": doc["sha256"],
    }


def expected(row):
    require(bool(row["supplier"]), "Missing supplier")
    require(len(row["lines"]) == 2, "Missing line")
    subtotal = 0
    for line in row["lines"]:
        require(bool(line["item"]), "Missing item")
        require(re.fullmatch(r"[1-9][0-9]{0,3}", line["qty"] or ""), "Check quantity")
        amount = int(line["qty"]) * cents(line["unit"])
        require(amount == cents(line["line"]), "Check line amount")
        subtotal += amount
    discount = cents(row["discount"])
    require(discount <= subtotal, "Check discount")
    return subtotal - discount


def check(rows, decision=None):
    """No individual exception, missing page, or second copy may slip into the sum."""
    require(len(rows) == 5, "Expected five pages. Check for missing or repeated scans.")
    ids = Counter(row["invoice"] for row in rows)
    checked = 0
    held = []
    results = []
    for n, row in enumerate(rows, 1):
        due = None
        delta = None
        reason = None
        revised = decision is not None and decision["page"] == n
        value = decision["after"] if revised else row["read"]
        try:
            require(row["invoice"] and ids[row["invoice"]] == 1, "Check duplicate or missing ID")
            require(row["invoice"] == f"DEMO-{n:02d}", "Check invoice order")
            due = expected(row)
            delta = cents(value) - due
            require(delta == 0, "Check total")
            checked += due
        except Hold as exc:
            reason = str(exc)
            held.append(n)
        results.append({**row, "page": n, "reason": reason, "due_cents": due,
                        "delta_cents": delta, "value": value, "reviewed": revised})
    return {"pages": results, "held": held, "checked_cents": checked,
            "total_cents": None if held else checked}


def make_decision(before, proof, page, amount, image_hash):
    require(type(page) is int and before["held"] == [page], "Open the one held page first.")
    item = before["pages"][page - 1]
    require(item["reason"] == "Check total", "This defect needs a fresh scan.")
    require(image_hash == item["image_sha256"], "The print differs from the checkpoint.")
    require(cents(amount) == item["due_cents"], "That number still disagrees with the lines.")
    return {"snapshot": proof, "page": page, "image_sha256": image_hash,
            "before": item["read"], "after": amount}


def put_once(path, data):
    # Exclusive create. An interrupted write fails integrity checks on the next read.
    try:
        with path.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError as e:
        raise Hold("A record already exists. Reopen the batch.") from e


def load_bytes(path, limit=65536):
    require(not path.is_symlink() and path.is_file(), "Record unavailable. Check the receipt.")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    require(0 < len(data) <= limit, "Broken checkpoint.")
    return data


def get_decision(path, before, proof):
    if not path.exists():
        return None
    raw = load_bytes(path, 4096)
    doc = json.loads(raw)
    record = doc["decision"]
    require(encoded(doc) == raw and doc["sha256"] == sha(encoded(record)),
            "Correction checksum failed.")
    checked = make_decision(before, proof, record["page"], record["after"], record["image_sha256"])
    require(record == checked, "Correction refers to another checkpoint.")
    return record


def run(request, workspace, scratch):
    """Jobs share a checkpoint and an optional decision, never an in-memory session."""
    action = request["action"]
    require(action in ("scan", "resume", "correct"), "Unknown action.")
    session = request["session"]
    require(type(session) is str and re.fullmatch("[0-9a-f]{16}", session), "Invalid batch ID.")
    folder = workspace / ("one-bad-digit-" + session)
    marker = scratch / ("obd-" + session)
    start = now()
    job_id = secrets.token_hex(6)
    snapshot_file = folder / "scan.json"
    correction_file = folder / "correction.json"
    require(not folder.is_symlink(), "Invalid checkpoint directory.")
    if action == "scan":
        source = request["captures"]
        initial = check([read_page(doc) for doc in source])
        checkpoint = {"v": 1, "session": session, "captured_at": start, "job": job_id,
                      "captures": source, "first_check": initial}
        payload = encoded(checkpoint)
        require(len(payload) <= 65536, "Unexpected sample size.")
        try:
            folder.mkdir()
        except FileExistsError as e:
            raise Hold("That batch already exists.") from e
        marker.touch(exist_ok=False)
        put_once(snapshot_file, payload)
        proof = sha(payload)
    else:
        proof = request["proof"]

    raw = load_bytes(snapshot_file)
    require(sha(raw) == proof, "Receipt and checkpoint disagree. Review stopped.")
    state = json.loads(raw)
    require(state["v"] == 1 and state["session"] == session, "Wrong checkpoint version or batch.")
    rows = [read_page(doc) for doc in state["captures"]]
    before = check(rows)
    require(before == state["first_check"], "Replayed checks differ from the first run.")
    decision = get_decision(correction_file, before, proof)
    if action == "correct":
        proposed = make_decision(before, proof, request["page"], request["amount"],
                                 request["image_sha256"])
        if decision is None:
            put_once(correction_file, encoded({"decision": proposed, "sha256": sha(encoded(proposed))}))
            decision = get_decision(correction_file, before, proof)
        require(decision == proposed, "A different correction is already on disk.")
    return {
        "action": action, "session": session, "proof": proof, "bytes": len(raw),
        "first_job": state["job"], "job": job_id, "utc": start,
        "system": platform.system(), "machine": platform.machine(),
        "python": platform.python_version(), "scratch_visible": marker.is_file(),
        "decision": decision, "result": check(rows, decision),
    }


def execute(request, base, scratch):
    try:
        return {"ok": True, "event": run(request, base, scratch)}
    except Hold as e:
        return {"ok": False, "error": str(e)}
    except (OSError, KeyError, IndexError, ValueError, TypeError, AttributeError, csv.Error):
        return {"ok": False, "error": "Unreadable record. No total released."}


if __name__ == "__main__":
    req = json.load(sys.stdin)
    print(json.dumps(execute(req, Path.cwd(), Path(sys.argv[1])), separators=(",", ":")))
