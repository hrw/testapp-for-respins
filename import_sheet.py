#!/usr/bin/env python3
"""Import the Fedora QA "Build Test" Google Sheet into the tracker's SQLite DB.

The workbook has one tab per build test. To get ALL tabs, export as .xlsx:

    https://docs.google.com/spreadsheets/d/<ID>/export?format=xlsx

(CSV export grabs only a single tab: ?format=csv&gid=<tab gid>)

Usage:
  python import_sheet.py                    # import data/sheet.xlsx (all tabs)
  python import_sheet.py --url              # download the workbook, then import
  python import_sheet.py --tabs 20261215,20261117
  python import_sheet.py --csv data/sheet.csv     # single-tab CSV export
  python import_sheet.py --list             # parse & summarize only
  python import_sheet.py --fresh --url      # wipe the DB, then full import
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import urllib.request

import db as dbm

SHEET_XLSX_URL = ("https://docs.google.com/spreadsheets/d/"
                  "1-F1XcfDaRWFotryJCwfHc8-rWv46OVSWsq1om5ehjg4/export?format=xlsx")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_XLSX = os.path.join(BASE_DIR, "data", "sheet.xlsx")
DEFAULT_CSV = os.path.join(BASE_DIR, "data", "sheet.csv")

# canonical section names, in display order
GROUP_ORDER = [
    "ISO",
    "Live — USB / DVD",
    "Live — VM (VBox / VMware / libvirt)",
    "Install to VM (VBox / VMware / libvirt)",
    "Install to MS Hyper-V",
    "Install to HDD",
]

# sheet rows that start a new section (both the pre-header and the real header)
GROUP_PATTERNS = [
    (re.compile(r"^(boot in usb|live\s*[-–]\s*usb)", re.I), "Live — USB / DVD"),
    (re.compile(r"^(booting in vm|live\s*[-–]\s*vm)", re.I), "Live — VM (VBox / VMware / libvirt)"),
    (re.compile(r"^install (in|to) vm\b", re.I), "Install to VM (VBox / VMware / libvirt)"),
    (re.compile(r"^install to ms hyper-v", re.I), "Install to MS Hyper-V"),
    (re.compile(r"^install to hdd", re.I), "Install to HDD"),
]

# canonical test names (matched ignoring case/spaces/punctuation)
TEST_CANON = {
    "sha512sumchecksum": "Sha512sum Checksum",
    "grubchecksum": "Grub Checksum",
    "bootsuccess": "Boot Success",
    "login": "Login",
    "kernelverification": "Kernel Verification",
    "updatesinmb2mb": "Updates in MB (<2MB)",
    "anacondaransuccessfully": "Anaconda Ran Successfully",
}

# tester-name fixups (typos / casing seen in the sheet)
TESTER_ALIASES = {
    "sg": "SG", "nik": "Nik", "ger": "ger", "lsd": "lsd", "led": "led",
    "blu3sky": "Blu3Sky", "bul3sky": "Blu3Sky", "ls": "lsd",
}

# size units and English words that show up inside sign-off cells
# (e.g. "SG 495", "failled to build") — they are not testers
UNIT_WORDS = {"m", "k", "g", "b", "mb", "kb", "gb", "tb", "mib", "kib", "gib"}
STOPWORDS = {
    "to", "in", "on", "at", "of", "and", "the", "with", "from", "this", "not", "no",
    "get", "live", "cd", "vm", "vms", "oracle", "ram", "sd", "after", "before",
    "login", "screen", "blackscreen", "boot", "boots", "booting", "build", "built",
    "failled", "failed", "fail", "fails", "install", "installed", "installer",
    "kernel", "update", "updates", "gui", "iso", "usb", "dvd", "hdd",
    "vbox", "vmware", "libvirt",
}

# "Test name: long description ..." -> legend row (a test row is just "Name:")
LEGEND_ROW_RE = re.compile(r"^[^:]{1,40}:\s*\S")


def clean(value) -> str:
    if value is None:
        return ""
    s = str(value).replace("\u00a0", " ").replace("\u200b", "")
    return s.strip()


def norm_label(s: str) -> str:
    return s.strip().rstrip(":").strip()


def canon_test_name(label: str) -> str:
    name = norm_label(label)
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    return TEST_CANON.get(key, re.sub(r"\s+", " ", name))


def split_cell(text: str) -> tuple[list[str], str]:
    """Split a sign-off cell into (testers, note_text).

    Old tabs hold sizes ("SG 495", "ger 1.7M"), footnote markers ("(1)") and
    short remarks ("failled to build") inside the cells — those become the
    cell's note instead of bogus testers.
    """
    testers: list[str] = []
    frags: list[str] = []
    for tok in re.split(r"[,;/|\s]+", text or ""):
        cand = tok.strip(".*()[]<>")
        if not cand:
            continue
        low = cand.lower()
        if (re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,11}", cand)
                and low not in STOPWORDS and low not in UNIT_WORDS):
            name = TESTER_ALIASES.get(low, cand)
            if name not in testers:
                testers.append(name)
        else:
            frags.append(cand)
    return testers, " ".join(frags)


def parse_sheet(rows, tab_name: str = ""):
    """Parse one tab into a dict; returns None if it's not a build-test tab."""
    rows = [[clean(c) for c in row[:40]] for row in rows]
    rows = [row + [""] * 25 for row in rows]

    info = {"tab": tab_name, "release": "", "kernel": "",
            "targets": [], "tests": [], "results": [], "cell_notes": [],
            "legend": [], "notes": []}

    # header info: "Build Test: F45-20261215" / "kernel: 7.3.8-300"
    for row in rows[:5]:
        m = re.match(r"build test\s*:\s*(.+)", row[0], re.I)
        if m and not info["release"]:
            info["release"] = m.group(1).strip()
        m = re.match(r"kernel\s*:\s*(.+)", row[0], re.I)
        if m and not info["kernel"]:
            info["kernel"] = m.group(1).strip()

    # locate the "ISO :" row to learn the target columns
    header_idx = None
    for i, row in enumerate(rows[:15]):
        if norm_label(row[0]).lower() == "iso":
            header_idx = i
            break
    if header_idx is None:
        return None

    targets: list[str] = []
    for cell in rows[header_idx][1:]:
        if norm_label(cell).lower() == "iso":      # mirrored label = end of columns
            break
        if cell:
            targets.append(cell)
        elif targets:
            break
    if not targets:
        return None
    info["targets"] = targets

    mode = "tests"          # tests -> legend -> notes
    group = "ISO"           # rows before the first section header (sha512sum)
    last_note: dict[int, dict] = {}

    for row in rows[header_idx + 1:]:
        label = row[0]
        content = row[1:1 + len(targets)]
        has_content = any(content)

        if not label and not has_content:
            continue

        if mode == "notes":
            for idx, cell in enumerate(content):
                if not cell:
                    continue
                if ":" in cell[:30]:               # new note: "author: text"
                    author, _, text = cell.partition(":")
                    note = {"target": targets[idx], "author": author.strip(), "text": text.strip()}
                    info["notes"].append(note)
                    last_note[idx] = note
                elif idx in last_note:              # continuation line
                    last_note[idx]["text"] += "\n" + cell
                else:
                    note = {"target": targets[idx], "author": "", "text": cell}
                    info["notes"].append(note)
                    last_note[idx] = note
            continue

        if mode == "legend":
            if norm_label(label).lower() == "notes":
                mode = "notes"
                continue
            name, _, desc = label.partition(":")
            info["legend"].append((norm_label(name), desc.strip()))
            continue

        # --- tests mode ------------------------------------------------------
        # NB: section headers carry a mirrored label in the last column,
        # so match them by label regardless of "content"
        grp = None
        for pattern, gname in GROUP_PATTERNS:
            if pattern.match(label):
                grp = gname
                break
        if grp:
            group = grp
            continue

        if norm_label(label).lower() == "notes":
            mode = "notes"
            continue

        if LEGEND_ROW_RE.match(label):
            mode = "legend"
            name, _, desc = label.partition(":")
            info["legend"].append((norm_label(name), desc.strip()))
            continue

        name = canon_test_name(label)
        if not name:
            continue
        if (group, name) not in info["tests"]:
            info["tests"].append((group, name))
        for idx, cell in enumerate(content):
            testers, frag = split_cell(cell)
            for tester in testers:
                info["results"].append((group, name, targets[idx], tester))
            if frag:
                info["cell_notes"].append((group, name, targets[idx], frag))

    if not info["release"]:
        info["release"] = tab_name.strip()
    if not info["tests"]:
        return None
    return info


# ------------------------------------------------------------------ db writes

def ensure_by_name(cur, table: str, name: str) -> int:
    row = cur.execute(f"SELECT id FROM {table} WHERE lower(name) = lower(?)", (name,)).fetchone()
    if row:
        return row[0]
    cur.execute(f"INSERT INTO {table} (name) VALUES (?)", (name,))
    return cur.lastrowid


def ensure_group(cur, name: str) -> int:
    row = cur.execute("SELECT id FROM test_groups WHERE lower(name) = lower(?)", (name,)).fetchone()
    if row:
        return row[0]
    order = GROUP_ORDER.index(name) if name in GROUP_ORDER else 500
    cur.execute("INSERT INTO test_groups (name, sort_order) VALUES (?, ?)", (name, order))
    return cur.lastrowid


def ensure_test(cur, group_id: int, name: str, sort_order: int) -> int:
    row = cur.execute("SELECT id FROM tests WHERE group_id = ? AND lower(name) = lower(?)",
                      (group_id, name)).fetchone()
    if row:
        return row[0]
    cur.execute("INSERT INTO tests (group_id, name, sort_order) VALUES (?, ?, ?)",
                (group_id, name, sort_order))
    return cur.lastrowid


def ensure_tester(cur, name: str) -> int:
    name = TESTER_ALIASES.get(name.lower(), name)
    row = cur.execute("SELECT id FROM testers WHERE lower(name) = lower(?)", (name,)).fetchone()
    if row:
        return row[0]
    cur.execute("INSERT INTO testers (name) VALUES (?)", (name,))
    return cur.lastrowid


def import_release(conn, info) -> str:
    cur = conn.cursor()
    name = info["release"] or info["tab"]
    cur.execute(
        """INSERT INTO releases (name, kernel) VALUES (?, ?)
           ON CONFLICT(name) DO UPDATE SET kernel = excluded.kernel""",
        (name, info["kernel"]))
    release_id = cur.execute("SELECT id FROM releases WHERE name = ?", (name,)).fetchone()[0]

    # re-import replaces everything this release had
    for table in ("results", "cell_notes", "target_notes", "release_targets", "release_tests"):
        cur.execute(f"DELETE FROM {table} WHERE release_id = ?", (release_id,))

    target_ids = {}
    for order, tname in enumerate(info["targets"]):
        tid = ensure_by_name(cur, "targets", tname)
        target_ids[tname] = tid
        cur.execute("INSERT INTO release_targets (release_id, target_id, sort_order) VALUES (?, ?, ?)",
                    (release_id, tid, order))

    test_ids = {}
    group_seen: dict[int, int] = {}
    for gname, tname in info["tests"]:
        gid = ensure_group(cur, gname)
        order = group_seen.get(gid, 0)
        group_seen[gid] = order + 1
        tid = ensure_test(cur, gid, tname, order)
        test_ids[(gname, tname)] = tid
        cur.execute("INSERT INTO release_tests (release_id, test_id) VALUES (?, ?)",
                    (release_id, tid))

    for gname, tname, target_name, tester in info["results"]:
        cur.execute(
            """INSERT OR IGNORE INTO results (release_id, test_id, target_id, tester_id)
               VALUES (?, ?, ?, ?)""",
            (release_id, test_ids[(gname, tname)], target_ids[target_name],
             ensure_tester(cur, tester)))

    for note in info["notes"]:
        tid = target_ids.get(note["target"])
        if tid and note["text"].strip():
            cur.execute(
                "INSERT INTO target_notes (release_id, target_id, author, text) VALUES (?, ?, ?, ?)",
                (release_id, tid, note["author"][:60], note["text"]))

    for gname, tname, target_name, note in info["cell_notes"]:
        cur.execute(
            """INSERT INTO cell_notes (release_id, test_id, target_id, note, updated_at)
               VALUES (?, ?, ?, ?, datetime('now'))
               ON CONFLICT (release_id, test_id, target_id)
               DO UPDATE SET note = excluded.note""",
            (release_id, test_ids[(gname, tname)], target_ids[target_name], note))

    conn.commit()
    return name


def apply_legend(conn, legend) -> None:
    """Attach the 'what the tests mean' descriptions from the sheet."""
    cur = conn.cursor()
    tests = cur.execute("SELECT id, name FROM tests").fetchall()
    for raw_name, desc in legend:
        desc = re.sub(r"\s+", " ", desc).strip().lstrip(". ").strip()
        if not desc:
            continue
        lkey = re.sub(r"[^a-z0-9]", "", raw_name.lower())
        hit = False
        for t in tests:
            if re.sub(r"[^a-z0-9]", "", t[1].lower()) == lkey:
                cur.execute("UPDATE tests SET description = ? WHERE id = ?", (desc, t[0]))
                hit = True
        if not hit and lkey.startswith("installto"):   # "Install to HDD/VM: ..."
            cur.execute("UPDATE test_groups SET description = ? WHERE name LIKE 'Install to%'",
                        (desc,))
    conn.commit()


# ------------------------------------------------------------------ loaders

def load_xlsx_tabs(path: str):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    tabs = []
    for name in wb.sheetnames:
        rows = [list(row) for row in wb[name].iter_rows(values_only=True)]
        tabs.append((name, rows))
    wb.close()
    return tabs


def load_csv_tab(path: str):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    stem = os.path.splitext(os.path.basename(path))[0]
    return [(stem, rows)]


def download(url: str, dest: str) -> str:
    print(f"downloading {url}")
    urllib.request.urlretrieve(url, dest)
    return dest


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--xlsx", help="path to an .xlsx export (default: data/sheet.xlsx)")
    ap.add_argument("--csv", help="path to a single-tab CSV export")
    ap.add_argument("--url", nargs="?", const=SHEET_XLSX_URL, default=None,
                    help="download the workbook from Google Sheets (all tabs)")
    ap.add_argument("--tabs", help="comma-separated tab names to import (default: all)")
    ap.add_argument("--skip-tabs", help="comma-separated tab names to skip")
    ap.add_argument("--list", action="store_true", help="parse and summarize, do not write")
    ap.add_argument("--db", help="path to the SQLite file (default from db.py)")
    ap.add_argument("--fresh", action="store_true", help="delete the DB file first")
    args = ap.parse_args()

    # ---- load rows
    if args.url:
        src = download(args.url, args.xlsx or DEFAULT_XLSX)
        tabs = load_xlsx_tabs(src)
    elif args.csv:
        tabs = load_csv_tab(args.csv)
    elif args.xlsx:
        tabs = load_xlsx_tabs(args.xlsx)
    elif os.path.exists(DEFAULT_XLSX):
        tabs = load_xlsx_tabs(DEFAULT_XLSX)
    elif os.path.exists(DEFAULT_CSV):
        tabs = load_csv_tab(DEFAULT_CSV)
    else:
        print("no data/sheet.xlsx — use --url or --csv", file=sys.stderr)
        return 1

    only = {t.strip() for t in args.tabs.split(",")} if args.tabs else None
    skip = {t.strip() for t in args.skip_tabs.split(",")} if args.skip_tabs else None

    db_path = args.db or dbm.DB_PATH
    if args.fresh and os.path.exists(db_path):
        os.remove(db_path)
        print(f"removed {db_path}")
    dbm.init_db(db_path)
    conn = dbm.connect(db_path)

    parsed, legend, seen_names = [], [], {}
    for tab_name, rows in tabs:
        if only is not None and tab_name not in only:
            continue
        if skip and tab_name in skip:
            continue
        if only is None and re.search(r"\bmaster\b", tab_name, re.I):
            print(f"  skip tab {tab_name!r} (template)")
            continue
        info = parse_sheet(rows, tab_name)
        if info is None:
            print(f"  skip tab {tab_name!r} (not a build-test sheet)")
            continue
        if info["release"] in seen_names:
            print(f"  note: tab {tab_name!r} duplicates release {info['release']!r} "
                  f"(first seen in {seen_names[info['release']]!r}) — data replaced")
        seen_names[info["release"]] = tab_name
        legend.extend(info["legend"])
        parsed.append(info)
        print(f"  tab {tab_name!r:22} -> {info['release']:20} "
              f"{len(info['targets']):2} spins  {len(info['tests']):2} tests  "
              f"{len(info['results']):4} sign-offs  {len(info['cell_notes']):3} cell notes  "
              f"{len(info['notes']):2} notes")

    if args.list:
        return 0

    for info in parsed:
        import_release(conn, info)
    apply_legend(conn, legend)

    total = sum(len(i["results"]) for i in parsed)
    print(f"\nimported {len(parsed)} releases, {total} sign-offs "
          f"into {db_path}")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
