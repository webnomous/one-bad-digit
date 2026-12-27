#!/usr/bin/env python3
"""Send a single request to a new Python process on this computer or an Archil disk."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PAGES = {n: HERE / f"page-{n:02d}.png" for n in range(1, 6)}
SAMPLE_SHA = "c54bfa44a8c89b6127a76a2cc4c904c8f1d5a3bd99d584a49e92512ce56a78d1"
DISK = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}")
TICKET = re.compile(r"([a-f0-9]{16})\.([a-f0-9]{64})")


class ReviewError(Exception):
    pass


def fixtures():
    raw = (HERE / "captures.json").read_text(encoding="utf8").encode()
    if sha256(raw).hexdigest() != SAMPLE_SHA:
        raise ReviewError("Unexpected OCR data. This demo only accepts its bundled sample.")
    docs = json.loads(raw)
    for n, doc in enumerate(docs, 1):
        path = PAGES[n]
        if sha256(path.read_bytes()).hexdigest() != doc["sha256"]:
            raise ReviewError(f"Page {n} differs from the source print.")
    return docs


def ticket(event):
    return event["session"] + "." + event["proof"]


def make_request(action, receipt=None, page=None, amount=None):
    if action == "scan":
        return {"session": secrets.token_hex(8), "action": "scan", "captures": fixtures()}
    match = TICKET.fullmatch(receipt) if isinstance(receipt, str) else None
    if not match or action not in ("correct", "resume"):
        raise ReviewError("Use the full batch receipt from the scan.")
    # Rebuild the wire record from typed values. The receipt fields have fixed
    # widths, including any leading zeroes. No free-form command input is needed.
    req = {
        "action": "correct" if action == "correct" else "resume",
        "session": f"{int(match[1], 16):016x}",
        "proof": f"{int(match[2], 16):064x}",
    }
    if action == "correct":
        if type(page) is not int or page not in PAGES:
            raise ReviewError("Choose a page from 1 through 5.")
        if type(amount) is not str or not re.fullmatch(r"(0|[1-9][0-9]{0,6})\.[0-9]{2}", amount):
            raise ReviewError("Type the printed number with exactly two decimal places.")
        # Only the image digest travels across the handoff. Never resend the OCR table.
        path = PAGES[page]
        dollars, cents = map(int, amount.split("."))
        req.update(page=int(page), amount=f"{dollars}.{cents:02d}",
                   image_sha256=sha256(path.read_bytes()).hexdigest())
    return req


def invoke(args, *, folder=None, data=None):
    try:
        result = subprocess.run(args, cwd=folder, capture_output=True, text=True,
                                input=data, timeout=75, check=True)
    except FileNotFoundError as e:
        raise ReviewError("Command unavailable. Check Python or the Archil CLI on PATH.") from e
    except (OSError, subprocess.SubprocessError) as e:
        # CLI diagnostics can include account information. Keep them out of shared results.
        raise ReviewError("Worker unavailable. Check the workspace. Reopen before retrying a change.") from e
    try:
        answer = json.loads(result.stdout)
        if answer["ok"] is not True:
            raise ReviewError(answer["error"])
        return answer["event"]
    except (ValueError, TypeError, KeyError) as e:
        raise ReviewError("No valid worker response. No batch total.") from e


def send(req, disk=None, local=None):
    data = json.dumps(req, ensure_ascii=True, separators=(",", ":"))
    if disk is None:
        folder = Path(local) if local else HERE / ".reviews"
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as scratch:
            args = [sys.executable, "-I", "-B", str(HERE / "worker.py"), str(Path(scratch).resolve())]
            return invoke(args, folder=folder, data=data)
    if not DISK.fullmatch(disk):
        raise ReviewError("Use a simple disk name or ID.")
    # Non-streamed disk exec has no stdin. Pass JSON as one quoted argument to
    # a fixed printf format and feed its output to the worker in the same job.
    source = (HERE / "worker.py").read_text(encoding="utf8")
    command = ("set -eu\ntest \"$PWD\" = /mnt/archil\n"
               f"printf '%s\\n' {shlex.quote(data)} | "
               f"python3 -I -B -c {shlex.quote(source)} /tmp\n")
    return invoke(["archil", "disk", "exec", disk, command])


def money(value):
    return "$%d.%02d" % divmod(value, 100) if value is not None else "WITHHELD"


def describe(e, disk):
    r = e["result"]
    print("Archil disk" if disk else "Local folder", "|", e["action"], "| job", e["job"])
    print("Receipt", ticket(e))
    print("Scan scratch file", "present" if e["scratch_visible"] else "absent",
          "| Checkpoint", e["bytes"], "bytes")
    for item in r["pages"]:
        name = item["invoice"] or "(unreadable)"
        status = item["reason"] or ("reviewed" if item["reviewed"] else "balanced")
        print(f"  {name}  {item['supplier'] or '?':<24}  {item['value'] or '?':>8}  {status}")
    if e["decision"]:
        d = e["decision"]
        print("Recorded correction", d["before"], "->", d["after"])
    print("Checked", money(r["checked_cents"]), "| Batch", money(r["total_cents"]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--disk", help="Use an existing dedicated Archil disk. Each action uses one call.")
    mode.add_argument("--local", type=Path, help="Local checkpoint directory (default .reviews)")
    p.add_argument("--json", action="store_true", help="Print the full event instead of the short report")
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("scan", help="Read five saved OCR tables and write a receipt.")
    sub.add_parser("resume", help="Read the verified checkpoint.").add_argument("receipt")
    fix = sub.add_parser("correct", help="Enter a total you read on the source image.")
    fix.add_argument("receipt")
    fix.add_argument("page", type=int)
    fix.add_argument("amount", help="Example format 12.34")
    args = p.parse_args()
    try:
        req = make_request(args.action, getattr(args, "receipt", None),
                           getattr(args, "page", None), getattr(args, "amount", None))
        event = send(req, args.disk, args.local)
        if args.json:
            print(json.dumps(event, indent=2))
        else:
            describe(event, args.disk)
    except (ReviewError, OSError) as e:
        p.exit(2, f"Review stopped. {e}\n")


if __name__ == "__main__":
    main()
