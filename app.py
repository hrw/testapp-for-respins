#!/usr/bin/env python3
"""Fedora QA – Build Test Tracker (Flask + SQLite)."""
import datetime
import os
import re
import sqlite3

import db as dbm
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, url_for)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("QAT_SECRET", "respins-tracker-dev-key")
app.config["DB_PATH"] = dbm.DB_PATH
dbm.init_db()


def get_db():
    if "db" not in g:
        g.db = dbm.connect()
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def q(sql, args=()):
    return get_db().execute(sql, args).fetchall()


def q1(sql, args=()):
    return get_db().execute(sql, args).fetchone()


# builds are named after their build date, e.g. "F45-20261215"
_DATE_RE = re.compile(r"\d{8}")

# Fedora badges for respins testing — https://badges.fedoraproject.org/category/respins
RESPIN_BADGE_STEPS = (1, 10, 20, 30, 40, 50)


def release_sort_key(r):
    """Newest first: sort by the YYYYMMDD embedded in the name, id as tie-break.

    Builds without a date in the name (freshly created ones) count as newest.
    """
    m = _DATE_RE.search(r["name"])
    return (m.group(0) if m else "99999999", r["id"])


def latest_release_id(exclude=None):
    rows = sorted(({"id": r["id"], "name": r["name"]} for r in q("SELECT id, name FROM releases")),
                  key=release_sort_key, reverse=True)
    for r in rows:
        if r["id"] != exclude:
            return r["id"]
    return None


def get_release(ident):
    """Look up a release by its name; numeric ids keep working as a fallback."""
    rel = q1("SELECT * FROM releases WHERE name = ?", (ident,))
    if rel is None and ident.isdigit():
        rel = q1("SELECT * FROM releases WHERE id = ?", (int(ident),))
    return rel


# --------------------------------------------------------------------- index

@app.get("/")
def index():
    rel_rows = q("SELECT * FROM releases")
    n_tests = {r["release_id"]: r["n"] for r in
               q("SELECT release_id, COUNT(*) AS n FROM release_tests GROUP BY release_id")}
    n_targets = {r["release_id"]: r["n"] for r in
                 q("SELECT release_id, COUNT(*) AS n FROM release_targets GROUP BY release_id")}
    signoffs = {r["release_id"]: r["n"] for r in
                q("SELECT release_id, COUNT(*) AS n FROM results GROUP BY release_id")}
    done = {r["release_id"]: r["n"] for r in q("""
        SELECT x.release_id, COUNT(DISTINCT x.test_id || '-' || x.target_id) AS n
        FROM results x
        JOIN release_tests    rt ON rt.release_id = x.release_id AND rt.test_id   = x.test_id
        JOIN release_targets tg ON tg.release_id = x.release_id AND tg.target_id = x.target_id
        GROUP BY x.release_id
    """)}

    releases = []
    for r in rel_rows:
        rid = r["id"]
        total = n_tests.get(rid, 0) * n_targets.get(rid, 0)
        d = done.get(rid, 0)
        releases.append({
            "id": rid, "name": r["name"], "kernel": r["kernel"],
            "created_at": r["created_at"], "done": d, "total": total,
            "pct": round(100 * d / total) if total else 0,
            "signoffs": signoffs.get(rid, 0),
        })
    releases.sort(key=release_sort_key, reverse=True)
    return render_template("index.html", releases=releases)


# -------------------------------------------------------------- release grid

@app.get("/release/<name>")
def release(name):
    rel = get_release(name)
    if rel is None:
        abort(404)
    rid = rel["id"]

    targets = q("""
        SELECT t.* FROM targets t
        JOIN release_targets rt ON rt.target_id = t.id
        WHERE rt.release_id = ?
        ORDER BY rt.sort_order, t.sort_order
    """, (rid,))

    test_rows = q("""
        SELECT te.*, g.sort_order AS group_order
        FROM tests te
        JOIN release_tests rts ON rts.test_id = te.id
        JOIN test_groups g     ON g.id = te.group_id
        WHERE rts.release_id = ?
        ORDER BY g.sort_order, te.sort_order, te.id
    """, (rid,))

    cells = {}
    for row in q("""
        SELECT r.test_id, r.target_id, r.tester_id, x.name AS tester_name
        FROM results r JOIN testers x ON x.id = r.tester_id
        WHERE r.release_id = ?
    """, (rid,)):
        cells.setdefault((row["test_id"], row["target_id"]), []).append(
            {"id": row["tester_id"], "name": row["tester_name"]})
    for signers in cells.values():
        signers.sort(key=lambda s: s["name"].lower())

    cell_notes = {(row["test_id"], row["target_id"]): row["note"]
                  for row in q("SELECT test_id, target_id, note FROM cell_notes WHERE release_id = ?",
                               (rid,))}

    target_notes = {}
    for row in q("SELECT * FROM target_notes WHERE release_id = ? ORDER BY id", (rid,)):
        target_notes.setdefault(row["target_id"], []).append(row)

    testers = [{"id": t["id"], "name": t["name"]}
               for t in q("SELECT * FROM testers ORDER BY name COLLATE NOCASE")]

    groups, by_gid = [], {}
    for t in test_rows:
        if t["group_id"] not in by_gid:
            grp = q1("SELECT * FROM test_groups WHERE id = ?", (t["group_id"],))
            entry = {"id": grp["id"], "name": grp["name"],
                     "description": grp["description"], "tests": []}
            by_gid[t["group_id"]] = entry
            groups.append(entry)
        by_gid[t["group_id"]]["tests"].append(t)

    n_tests = len(test_rows)
    target_pct = {}
    for t in targets:
        signed = {tid for (tid, tgid) in cells if tgid == t["id"]}
        target_pct[t["id"]] = round(100 * len(signed) / n_tests) if n_tests else 0

    total = n_tests * len(targets)
    rel_pct = round(100 * len(cells) / total) if total else 0

    legend = {}
    for t in test_rows:
        if t["description"]:
            legend.setdefault(t["name"], t["description"])

    today = datetime.date.today().strftime("%Y%m%d")
    suggested_name = _DATE_RE.sub(today, rel["name"])

    return render_template(
        "release.html",
        release=rel, targets=targets, groups=groups, cells=cells,
        cell_notes=cell_notes, target_notes=target_notes, testers=testers,
        target_pct=target_pct, legend=list(legend.items()), rel_pct=rel_pct,
        suggested_name=suggested_name,
        releases=sorted(({"id": r["id"], "name": r["name"]}
                         for r in q("SELECT id, name FROM releases")),
                        key=release_sort_key, reverse=True),
    )


# -------------------------------------------------------------- tester stats

@app.get("/testers")
def testers_page():
    releases_total = q1("SELECT COUNT(*) AS n FROM releases")["n"]
    rel_names = {r["id"]: r["name"] for r in q("SELECT id, name FROM releases")}

    per_tester = {}
    for row in q("SELECT DISTINCT tester_id, release_id FROM results"):
        per_tester.setdefault(row["tester_id"], []).append(row["release_id"])

    testers = []
    for t in q("""
        SELECT t.id, t.name,
               COUNT(DISTINCT r.release_id) AS releases,
               COUNT(r.id) AS signoffs
        FROM testers t
        LEFT JOIN results r ON r.tester_id = t.id
        GROUP BY t.id
    """):
        rids = per_tester.get(t["id"], [])
        last = max(rids, key=lambda rid: release_sort_key({"name": rel_names[rid], "id": rid})) if rids else None
        earned = [s for s in RESPIN_BADGE_STEPS if s <= t["releases"]]
        nxt = next((s for s in RESPIN_BADGE_STEPS if s > t["releases"]), None)
        testers.append({
            "id": t["id"], "name": t["name"],
            "releases": t["releases"], "signoffs": t["signoffs"],
            "pct": round(100 * t["releases"] / releases_total) if releases_total else 0,
            "last_release_id": last,
            "last_release_name": rel_names.get(last, "—") if last else "—",
            "badges": [{"step": s, "img": f"badges/respins-testing-{s}.png"} for s in earned],
            "next_badge": {"step": nxt, "img": f"badges/respins-testing-{nxt}.png"} if nxt else None,
        })
    testers.sort(key=lambda t: (-t["releases"], -t["signoffs"], t["name"].lower()))
    return render_template("testers.html", testers=testers, releases_total=releases_total)


# -------------------------------------------------------------------- api

@app.post("/api/cell")
def api_cell():
    d = request.get_json(silent=True) or {}
    try:
        rid, test_id, target_id = (int(d[k]) for k in ("release", "test", "target"))
        tester_ids = sorted({int(x) for x in (d.get("testers") or [])})
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "invalid request"}), 400
    note = (d.get("note") or "").strip()[:2000]

    if q1("SELECT id FROM releases WHERE id = ?", (rid,)) is None:
        return jsonify({"error": "unknown release"}), 404
    if q1("SELECT 1 FROM release_tests WHERE release_id = ? AND test_id = ?",
          (rid, test_id)) is None:
        return jsonify({"error": "test is not part of this release"}), 400
    if q1("SELECT 1 FROM release_targets WHERE release_id = ? AND target_id = ?",
          (rid, target_id)) is None:
        return jsonify({"error": "target is not part of this release"}), 400
    for tid in tester_ids:
        if q1("SELECT id FROM testers WHERE id = ?", (tid,)) is None:
            return jsonify({"error": "unknown tester"}), 400

    db = get_db()
    db.execute("DELETE FROM results WHERE release_id = ? AND test_id = ? AND target_id = ?",
               (rid, test_id, target_id))
    for tid in tester_ids:
        db.execute("INSERT INTO results (release_id, test_id, target_id, tester_id) VALUES (?, ?, ?, ?)",
                   (rid, test_id, target_id, tid))
    if note:
        db.execute("""
            INSERT INTO cell_notes (release_id, test_id, target_id, note, updated_at)
            VALUES (?, ?, ?, ?, datetime('now'))
            ON CONFLICT (release_id, test_id, target_id)
            DO UPDATE SET note = excluded.note, updated_at = excluded.updated_at
        """, (rid, test_id, target_id, note))
    else:
        db.execute("DELETE FROM cell_notes WHERE release_id = ? AND test_id = ? AND target_id = ?",
                   (rid, test_id, target_id))
    db.commit()

    test = q1("SELECT * FROM tests WHERE id = ?", (test_id,))
    target = q1("SELECT * FROM targets WHERE id = ?", (target_id,))
    signers = [{"id": row["tester_id"], "name": row["name"]} for row in q("""
        SELECT r.tester_id, x.name FROM results r
        JOIN testers x ON x.id = r.tester_id
        WHERE r.release_id = ? AND r.test_id = ? AND r.target_id = ?
        ORDER BY x.name COLLATE NOCASE
    """, (rid, test_id, target_id))]
    row = q1("SELECT note FROM cell_notes WHERE release_id = ? AND test_id = ? AND target_id = ?",
             (rid, test_id, target_id))
    html = render_template("_cell.html", test=test, target=target,
                           signers=signers, note=row["note"] if row else "")

    return jsonify({
        "html": html,
        "target_done": q1("""
            SELECT COUNT(DISTINCT r.test_id) AS n FROM results r
            JOIN release_tests rt ON rt.release_id = r.release_id AND rt.test_id = r.test_id
            WHERE r.release_id = ? AND r.target_id = ?
        """, (rid, target_id))["n"],
        "target_total": q1("SELECT COUNT(*) AS n FROM release_tests WHERE release_id = ?", (rid,))["n"],
        "release_done": q1("""
            SELECT COUNT(DISTINCT r.test_id || '-' || r.target_id) AS n FROM results r
            JOIN release_tests    rt ON rt.release_id = r.release_id AND rt.test_id   = r.test_id
            JOIN release_targets tg ON tg.release_id = r.release_id AND tg.target_id = r.target_id
            WHERE r.release_id = ?
        """, (rid,))["n"],
        "release_total": q1("""
            SELECT (SELECT COUNT(*) FROM release_tests    WHERE release_id = ?)
                 * (SELECT COUNT(*) FROM release_targets WHERE release_id = ?) AS n
        """, (rid, rid))["n"],
    })


def add_tester(name):
    name = (name or "").strip()[:40]
    if not name:
        return None, "name required"
    db = get_db()
    db.execute("INSERT OR IGNORE INTO testers (name) VALUES (?)", (name,))
    db.commit()
    row = q1("SELECT id, name FROM testers WHERE name = ?", (name,))
    return {"id": row["id"], "name": row["name"]}, None


@app.post("/api/testers")
def api_testers():
    d = request.get_json(silent=True) or {}
    tester, err = add_tester(d.get("name"))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(tester)


@app.post("/testers/add")
def testers_add():
    add_tester(request.form.get("name"))
    return redirect(request.referrer or url_for("index"))


# ------------------------------------------------------------------- forms

@app.post("/notes/add")
def notes_add():
    rel = get_release(request.form.get("release") or "")
    rid = rel["id"] if rel else None
    tid = request.form.get("target", type=int)
    text = (request.form.get("text") or "").strip()
    author = (request.form.get("author") or "").strip()[:60]
    if rid and tid and text:
        db = get_db()
        db.execute("INSERT INTO target_notes (release_id, target_id, author, text) VALUES (?, ?, ?, ?)",
                   (rid, tid, author, text))
        db.commit()
    return redirect((request.referrer or url_for("index")) + "#notes")


@app.post("/notes/<int:nid>/delete")
def notes_delete(nid):
    row = q1("SELECT release_id FROM target_notes WHERE id = ?", (nid,))
    if row is not None:
        db = get_db()
        db.execute("DELETE FROM target_notes WHERE id = ?", (nid,))
        db.commit()
    return redirect(request.referrer or url_for("index"))


@app.post("/releases/add")
def releases_add():
    name = (request.form.get("name") or "").strip()
    kernel = (request.form.get("kernel") or "").strip()
    if not name:
        return redirect(url_for("index"))
    db = get_db()
    try:
        db.execute("INSERT INTO releases (name, kernel) VALUES (?, ?)", (name, kernel))
        db.commit()
    except sqlite3.IntegrityError:
        flash(f'Release "{name}" already exists.')
        return redirect(request.referrer or url_for("index"))
    rel = q1("SELECT id FROM releases WHERE name = ?", (name,))

    # start from an existing build's spins & tests (default: the most recent one)
    source = request.form.get("copy_from", type=int)
    if source is None or q1("SELECT id FROM releases WHERE id = ?", (source,)) is None:
        source = latest_release_id(exclude=rel["id"])
    if source is not None:
        db.execute("""INSERT OR IGNORE INTO release_targets (release_id, target_id, sort_order)
                      SELECT ?, target_id, sort_order FROM release_targets WHERE release_id = ?""",
                   (rel["id"], source))
        db.execute("""INSERT OR IGNORE INTO release_tests (release_id, test_id)
                      SELECT ?, test_id FROM release_tests WHERE release_id = ?""",
                   (rel["id"], source))
        db.commit()
    return redirect(url_for("release", name=name))


@app.post("/release/<name>/delete")
def releases_delete(name):
    rel = get_release(name)
    if rel is not None:
        db = get_db()
        db.execute("DELETE FROM releases WHERE id = ?", (rel["id"],))
        db.commit()
    return redirect(url_for("index"))


# --------------------------------------------------------- structure editing

@app.get("/release/<name>/structure")
def structure(name):
    rel = get_release(name)
    if rel is None:
        abort(404)
    rid = rel["id"]

    in_rel = {row["target_id"]: row["sort_order"]
              for row in q("SELECT target_id, sort_order FROM release_targets WHERE release_id = ?", (rid,))}
    targets = [dict(t) for t in q("SELECT * FROM targets")]
    for t in targets:
        t["in_release"] = t["id"] in in_rel
        t["sort_order"] = in_rel.get(t["id"])
    ordered = sorted((t for t in targets if t["in_release"]),
                     key=lambda t: (t["sort_order"], t["id"]))
    for i, t in enumerate(ordered):
        t["first"] = i == 0
        t["last"] = i == len(ordered) - 1
    rest = sorted((t for t in targets if not t["in_release"]), key=lambda t: t["name"].lower())
    targets = ordered + rest

    test_ids = {row["test_id"] for row in q("SELECT test_id FROM release_tests WHERE release_id = ?", (rid,))}
    groups = []
    for g in q("SELECT * FROM test_groups ORDER BY sort_order, name"):
        tests = [dict(t) for t in q("SELECT * FROM tests WHERE group_id = ? ORDER BY sort_order, id", (g["id"],))]
        for i, t in enumerate(tests):
            t["in_release"] = t["id"] in test_ids
            t["first"] = i == 0
            t["last"] = i == len(tests) - 1
        groups.append({**dict(g), "tests": tests})

    return render_template("structure.html", release=rel, targets=targets, groups=groups)


@app.post("/release/<name>/targets/add")
def structure_target_add(name):
    rel = get_release(name)
    if rel is None:
        abort(404)
    rid = rel["id"]
    tname = (request.form.get("name") or "").strip()
    if tname:
        db = get_db()
        row = q1("SELECT id FROM targets WHERE lower(name) = lower(?)", (tname,))
        tid = row["id"] if row else None
        if tid is None:
            db.execute("INSERT INTO targets (name) VALUES (?)", (tname,))
            tid = q1("SELECT last_insert_rowid() AS id")["id"]
        order = q1("SELECT COALESCE(MAX(sort_order) + 1, 0) AS o FROM release_targets WHERE release_id = ?",
                   (rid,))["o"]
        db.execute("INSERT OR IGNORE INTO release_targets (release_id, target_id, sort_order) VALUES (?, ?, ?)",
                   (rid, tid, order))
        db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.post("/release/<name>/targets/<int:tid>/remove")
def structure_target_remove(name, tid):
    rel = get_release(name)
    if rel is None:
        abort(404)
    rid = rel["id"]
    db = get_db()
    db.execute("DELETE FROM release_targets WHERE release_id = ? AND target_id = ?", (rid, tid))
    db.execute("DELETE FROM results WHERE release_id = ? AND target_id = ?", (rid, tid))
    db.execute("DELETE FROM cell_notes WHERE release_id = ? AND target_id = ?", (rid, tid))
    db.execute("DELETE FROM target_notes WHERE release_id = ? AND target_id = ?", (rid, tid))
    # a spin no build uses anymore disappears entirely
    db.execute("""DELETE FROM targets WHERE id = ?
                  AND NOT EXISTS (SELECT 1 FROM release_targets WHERE target_id = ?)""", (tid, tid))
    db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.post("/release/<name>/targets/<int:tid>/rename")
def structure_target_rename(name, tid):
    rel = get_release(name)
    if rel is None:
        abort(404)
    new = (request.form.get("name") or "").strip()
    if new:
        if q1("SELECT id FROM targets WHERE lower(name) = lower(?) AND id != ?", (new, tid)):
            flash(f'Spin "{new}" already exists.')
        else:
            db = get_db()
            db.execute("UPDATE targets SET name = ? WHERE id = ?", (new, tid))
            db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.post("/release/<name>/targets/<int:tid>/move")
def structure_target_move(name, tid):
    rel = get_release(name)
    if rel is None:
        abort(404)
    ids = [r["target_id"] for r in q(
        "SELECT target_id FROM release_targets WHERE release_id = ? ORDER BY sort_order, target_id",
        (rel["id"],))]
    if tid in ids:
        i = ids.index(tid)
        j = i - 1 if request.form.get("dir") == "up" else i + 1
        if 0 <= j < len(ids):
            ids[i], ids[j] = ids[j], ids[i]
        db = get_db()
        db.executemany("UPDATE release_targets SET sort_order = ? WHERE release_id = ? AND target_id = ?",
                       [(n, rel["id"], t) for n, t in enumerate(ids)])
        db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.post("/release/<name>/tests/add")
def structure_test_add(name):
    rel = get_release(name)
    if rel is None:
        abort(404)
    rid = rel["id"]
    tname = (request.form.get("name") or "").strip()
    gid = request.form.get("group_id", type=int)
    if tname and gid is not None and q1("SELECT id FROM test_groups WHERE id = ?", (gid,)):
        db = get_db()
        row = q1("SELECT id FROM tests WHERE group_id = ? AND lower(name) = lower(?)", (gid, tname))
        test_id = row["id"] if row else None
        if test_id is None:
            order = q1("SELECT COALESCE(MAX(sort_order) + 1, 0) AS o FROM tests WHERE group_id = ?",
                       (gid,))["o"]
            db.execute("INSERT INTO tests (group_id, name, sort_order) VALUES (?, ?, ?)", (gid, tname, order))
            test_id = q1("SELECT last_insert_rowid() AS id")["id"]
        db.execute("INSERT OR IGNORE INTO release_tests (release_id, test_id) VALUES (?, ?)", (rid, test_id))
        db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.post("/release/<name>/tests/<int:tid>/remove")
def structure_test_remove(name, tid):
    rel = get_release(name)
    if rel is None:
        abort(404)
    rid = rel["id"]
    db = get_db()
    db.execute("DELETE FROM release_tests WHERE release_id = ? AND test_id = ?", (rid, tid))
    db.execute("DELETE FROM results WHERE release_id = ? AND test_id = ?", (rid, tid))
    db.execute("DELETE FROM cell_notes WHERE release_id = ? AND test_id = ?", (rid, tid))
    # a test no build uses anymore disappears entirely
    db.execute("""DELETE FROM tests WHERE id = ?
                  AND NOT EXISTS (SELECT 1 FROM release_tests WHERE test_id = ?)""", (tid, tid))
    db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.post("/release/<name>/tests/<int:tid>/rename")
def structure_test_rename(name, tid):
    rel = get_release(name)
    if rel is None:
        abort(404)
    new = (request.form.get("name") or "").strip()
    test = q1("SELECT * FROM tests WHERE id = ?", (tid,))
    if new and test is not None:
        if q1("SELECT id FROM tests WHERE group_id = ? AND lower(name) = lower(?) AND id != ?",
              (test["group_id"], new, tid)):
            flash(f'Test "{new}" already exists in that section.')
        else:
            db = get_db()
            db.execute("UPDATE tests SET name = ? WHERE id = ?", (new, tid))
            db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.post("/release/<name>/tests/<int:tid>/move")
def structure_test_move(name, tid):
    rel = get_release(name)
    if rel is None:
        abort(404)
    test = q1("SELECT * FROM tests WHERE id = ?", (tid,))
    if test is not None:
        ids = [r["id"] for r in q(
            "SELECT id FROM tests WHERE group_id = ? ORDER BY sort_order, id", (test["group_id"],))]
        if tid in ids:
            i = ids.index(tid)
            j = i - 1 if request.form.get("dir") == "up" else i + 1
            if 0 <= j < len(ids):
                ids[i], ids[j] = ids[j], ids[i]
            db = get_db()
            db.executemany("UPDATE tests SET sort_order = ? WHERE id = ?", list(enumerate(ids)))
            db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.post("/release/<name>/groups/add")
def structure_group_add(name):
    rel = get_release(name)
    if rel is None:
        abort(404)
    gname = (request.form.get("name") or "").strip()
    if gname:
        if q1("SELECT id FROM test_groups WHERE lower(name) = lower(?)", (gname,)):
            flash(f'Section "{gname}" already exists.')
        else:
            db = get_db()
            order = q1("SELECT COALESCE(MAX(sort_order) + 1, 0) AS o FROM test_groups")["o"]
            db.execute("INSERT INTO test_groups (name, sort_order) VALUES (?, ?)", (gname, order))
            db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.post("/release/<name>/groups/<int:gid>/rename")
def structure_group_rename(name, gid):
    rel = get_release(name)
    if rel is None:
        abort(404)
    new = (request.form.get("name") or "").strip()
    if new:
        if q1("SELECT id FROM test_groups WHERE lower(name) = lower(?) AND id != ?", (new, gid)):
            flash(f'Section "{new}" already exists.')
        else:
            db = get_db()
            db.execute("UPDATE test_groups SET name = ? WHERE id = ?", (new, gid))
            db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.post("/release/<name>/groups/<int:gid>/remove")
def structure_group_remove(name, gid):
    rel = get_release(name)
    if rel is None:
        abort(404)
    db = get_db()
    db.execute("DELETE FROM test_groups WHERE id = ?", (gid,))
    db.commit()
    return redirect(url_for("structure", name=rel["name"]))


@app.errorhandler(404)
def not_found(_e):
    return render_template("error.html", code=404, message="Nothing here."), 404


if __name__ == "__main__":
    app.run(host=os.environ.get("QAT_HOST", "127.0.0.1"),
            port=int(os.environ.get("QAT_PORT", "5000")),
            debug=os.environ.get("QAT_DEBUG", "0") == "1",
            use_reloader=False)
