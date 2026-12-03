#!/usr/bin/env python3
"""Runs the deploy's own rsync and permission steps from deploy-prod-cpanel.yml against a throwaway folder.

`ssh` is replaced by a stand-in that runs the remote command locally (rsync included). api/writable, api/.env*
and the web root's server-owned entries must survive; stale code must go.
"""
import os, pathlib, subprocess, sys, tempfile
import yaml

REPO = pathlib.Path(__file__).resolve().parents[2]
WF = yaml.safe_load((REPO / ".github/workflows/deploy-prod-cpanel.yml").read_text(encoding="utf-8"))
STEPS = {s.get("name"): s.get("run") for s in WF["jobs"]["deploy"]["steps"]}
ORDER = ["Rsync server-php to public_html/api", "Rsync web/dist to public_html", "Rsync dedicated QA worker", "Fix file permissions via SSH"]
failures = []


def check(ok, what):
    print(("  ok   " if ok else "  FAIL ") + what)
    if not ok:
        failures.append(what)


def put(path, text="x", mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if mode:
        path.chmod(mode)


tmp = pathlib.Path(tempfile.mkdtemp())
src, root, worker, fake = tmp / "src", tmp / "public_html", tmp / "worker", tmp / "bin"
api = root / "api"
for name in ("server-php/index.php", "server-php/app/New.php", "server-php/writable/uploads/.gitkeep", "server-php/tests/T.php",
             "web/dist/index.html", "worker/dist/index.js"):
    put(src / name, "new")
KEPT = {"api/writable/ops/beat.json": 0o600, "api/writable/uploads/a/b/c.pdf": 0o640, "api/writable/session/s1": 0o600,
        "api/writable/.qa_seed_complete": 0o644, "api/writable/new-folder/x": 0o604, "api/.env": 0o600, "api/.env.bak": 0o600,
        ".well-known/acme-challenge/t": 0o644, ".user.ini": 0o644, "php.ini": 0o644}
for name, mode in KEPT.items():
    put(root / name, "keep " + name, mode)
(api / "writable/uploads").chmod(0o2770)
put(api / "app/Old.php"); put(root / "assets/old.js")
put(worker / ".env", "keep", 0o600); put(worker / ".runtime/home/f", "keep", 0o600); put(worker / "dist/old.js"); put(worker / "node_modules/m/i.js")
put(fake / "ssh", """#!/bin/bash
while [ $# -gt 0 ]; do case "$1" in -i|-p|-o|-l) shift 2 ;; -*) shift ;; *) shift; break ;; esac; done
exec bash -c "$*"
""", 0o755)


def state(base, only=None):
    out = {}
    for p in sorted(base.rglob("*")):
        st = p.lstat()
        out[str(p.relative_to(base))] = (st.st_ino, st.st_mode, st.st_uid, st.st_mtime_ns, p.read_text() if p.is_file() else "")
    return out


before = state(api / "writable"), state(worker / ".runtime")
kept = {n: (root / n).stat() for n in KEPT}
env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "PROD_REMOTE_ROOT": str(root), "PROD_SSH_USER": "u", "PROD_SSH_HOST": "h",
       "PROD_SSH_PORT": "22", "SSH_OPTS": WF["env"]["SSH_OPTS"], "QA_WORKER_PM2_NAME": "w"}
for turn in (1, 2):
    for name in ORDER:
        script = STEPS[name].replace("/home/qaaicountly/aicountly-qa-worker", str(worker))
        r = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], cwd=src, env=env, capture_output=True, text=True)
        check(r.returncode == 0, f"run {turn}: {name} {r.stderr[-300:]}")
    check((state(api / "writable"), state(worker / ".runtime")) == before, "writable/ and a worker dot folder: same inode, mode, time, content")
    check(all((root / n).exists() and (root / n).stat().st_ino == st.st_ino and (root / n).stat().st_mode == st.st_mode for n, st in kept.items()),
          "api/.env*, .well-known and PHP settings kept as they were")
check((api / "app/New.php").exists() and not (api / "app/Old.php").exists() and not (root / "assets/old.js").exists()
      and not (worker / "dist/old.js").exists() and not (api / "tests").exists(), "new code in place, stale code gone, tests not sent")
check((worker / ".env").exists() and (worker / "node_modules/m/i.js").exists(), "worker .env and node_modules kept")
check(WF["concurrency"]["cancel-in-progress"] is False, "a running deploy is never cancelled")
print("FAILED" if failures else "All deploy checks passed.")
sys.exit(1 if failures else 0)
