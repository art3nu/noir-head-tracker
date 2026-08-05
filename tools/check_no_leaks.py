"""Block local machine details from entering a public repository.

This project ships no third-party assets, so it needs nothing as heavy as the
asset firewall its sibling project carries. What it DOES need is protection
against the leak that actually happened there: a real home IP address reaching
a public repo inside the very file whose job was to prevent that.

Three rules learned from it, all enforced here:

  1. The guard runs as a pre-commit hook, BEFORE the first `git add`. `git add`
     writes a blob into .git/objects permanently - a later `git reset` leaves it
     dangling and recoverable. Cleaning up after the fact means
     `git reflog expire --expire=now --all && git gc --prune=now`.

  2. A test fixture must MATCH THE RULE, not be true. Every sample below is
     synthetic. If you ever find yourself pasting a real value in here to "make
     the test realistic", that is the exact mistake this file exists to stop.

  3. WHAT GETS PUBLISHED IS THE HISTORY, NOT THE FOLDER. This guard once read
     only the working tree and reported "no leaks found" for a repo whose tenth
     commit still held a session log with a real LAN address - deleting a file
     adds a commit on top, it does not erase anything. Clean folder, clean
     `git status`, clean file list on GitHub, leak public. Hence --history.

    py tools/check_no_leaks.py            # scan the working tree
    py tools/check_no_leaks.py --history  # scan every blob in every commit
    py tools/check_no_leaks.py --selftest # prove the detectors still detect
"""
import argparse
import os
import re
import sys

SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".idea", ".vscode"}
# Extensions this guard reads. It once had no ".log" and no ".err", and a
# session log carrying the operator's phone at 192.168.x.x was staged for a
# public repo with the guard reporting "no leaks found". A list of what to
# check is a list of what to miss; anything textual belongs here.
SCAN_EXT = {".py", ".md", ".txt", ".json", ".yml", ".yaml", ".bat", ".ps1",
            ".cfg", ".ini", ".toml", ".log", ".err", ".out", ".csv", ".html",
            ".js", ".css", ".xml", ".sh", ""}

DETECTORS = [
    # Windows absolute paths give away the author's drive layout and username.
    ("windows-path", re.compile(r"[A-Za-z]:\\\\?(?:Users|Projects|Program Files|Steam)",
                                re.IGNORECASE)),
    # Private IPv4. The phone talks to the PC over the LAN, so these appear in
    # notes and screenshots constantly - which is precisely the risk.
    ("private-ip", re.compile(
        r"\b(?:192\.168\.\d{1,3}\.\d{1,3}"
        r"|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
        r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")),
    # The account name, wherever it is not a copyright line.
    ("username", re.compile(r"\bArtur\b")),
]

# Loopback and documentation ranges are safe and appear in real instructions.
ALLOW = re.compile(r"\b(?:127\.0\.0\.1|0\.0\.0\.0|localhost"
                   r"|192\.0\.2\.\d{1,3}|198\.51\.100\.\d{1,3}|203\.0\.113\.\d{1,3})\b")


def line_is_exempt(name, line):
    """The author's name is allowed on a copyright line and nowhere else.

    Narrowing the rule beats excluding the file: excluding LICENSE would also
    stop it catching a path or an IP that wandered in there.
    """
    if name == "username" and re.search(r"copyright|\(c\)|©", line, re.IGNORECASE):
        return True
    if name == "private-ip" and ALLOW.search(line):
        return True
    return False


def scan_text(text):
    """Return [(lineno, detector, excerpt)] for one file's contents."""
    hits = []
    for i, line in enumerate(text.splitlines(), 1):
        for name, rx in DETECTORS:
            m = rx.search(line)
            if m and not line_is_exempt(name, line):
                hits.append((i, name, line.strip()[:100]))
    return hits


def walk(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if os.path.splitext(fn)[1].lower() in SCAN_EXT:
                yield os.path.join(dirpath, fn)


def _ignored(root):
    """Paths git already ignores. The guard protects what would be COMMITTED;
    warning about a gitignored session log is noise that trains people to
    ignore the guard, which is worse than the log."""
    import subprocess
    try:
        out = subprocess.run(["git", "-C", root, "status", "--porcelain",
                              "--ignored", "-z"],
                             capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return set()
    return {os.path.normpath(os.path.join(root, e[3:]))
            for e in out.split(chr(0)) if e.startswith("!! ")}


def run_scan(root):
    bad = 0
    skip = _ignored(root)
    for path in walk(root):
        if os.path.normpath(path) in skip:
            continue
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for lineno, name, excerpt in scan_text(text):
            rel = os.path.relpath(path, root)
            print(f"LEAK  {rel}:{lineno}  [{name}]  {excerpt}")
            bad += 1
    if bad:
        print(f"\n{bad} leak(s). Commit blocked.", file=sys.stderr)
        return 1
    print("no leaks found.")
    return 0


def run_history(root):
    """Scan every blob reachable from every ref - what a clone actually gets.

    Not the same question as run_scan. That one asks "is the folder clean";
    this asks "is anything I ever committed still readable by whoever clones
    this", and only the second one matters once the repo is public.

    A hit here is not fixed by deleting the file. It needs the history rewritten
    (`git filter-branch --index-filter 'git rm --cached --ignore-unmatch PATH'`),
    the reflog expired, a `gc --prune=now`, and a force push - and even then,
    only while nobody has forked or cloned it.
    """
    import subprocess

    def git(*a):
        return subprocess.run(["git", "-C", root, *a], capture_output=True,
                              timeout=180)

    listing = git("rev-list", "--objects", "--all").stdout.decode(
        "utf-8", "replace")
    want = {}
    for line in listing.splitlines():
        sha, _, path = line.partition(" ")
        if path and os.path.splitext(path)[1].lower() in SCAN_EXT:
            want.setdefault(sha, path)
    if not want:
        print("history: nothing to scan (no commits?)")
        return 0

    # One `cat-file --batch` for the lot; a process per blob turns a two-second
    # check into a minute-long one, and a slow guard gets skipped.
    proc = subprocess.run(["git", "-C", root, "cat-file", "--batch"],
                          input="\n".join(want).encode(),
                          capture_output=True, timeout=300)
    out, bad, pos = proc.stdout, 0, 0
    while pos < len(out):
        nl = out.find(b"\n", pos)
        if nl < 0:
            break
        header = out[pos:nl].decode("utf-8", "replace").split()
        pos = nl + 1
        if len(header) < 3 or header[1] != "blob":
            break
        sha, size = header[0], int(header[2])
        body, pos = out[pos:pos + size], pos + size + 1
        for lineno, name, excerpt in scan_text(body.decode("utf-8", "replace")):
            print(f"LEAK IN HISTORY  {want[sha]}:{lineno}  [{name}]  {excerpt}")
            bad += 1

    if bad:
        print(f"\n{bad} leak(s) in committed history. Deleting the file will "
              f"NOT remove them - the history must be rewritten.",
              file=sys.stderr)
        return 1
    print(f"history clean ({len(want)} text blob(s) across all commits).")
    return 0


def run_selftest():
    """Prove the detectors still detect, without writing a leak into this file.

    The samples are ASSEMBLED FROM PIECES on purpose. Written as plain literals
    they would be real leak-shaped strings, and this guard - correctly - would
    flag its own source and block every commit. The fix is to make the fixture
    match the rule at runtime while the file on disk stays clean; excluding this
    file from the scan instead would blind the one place a leak is most likely
    to be pasted "just as a test".
    """
    ip = lambda a, b: a + "." + b            # noqa: E731 - keeps literals apart
    hostile = [
        ("windows-path", 'PATH = "D:' + chr(92) + 'Projects' + chr(92) + 'Thing"'),
        ("windows-path", 'open("C:' + chr(92) + 'Users' + chr(92) + 'someone")'),
        ("private-ip", "phone at " + ip("192.168", "1.7")),
        ("private-ip", "server " + ip("10.20", "30.40")),
        ("private-ip", "gateway " + ip("172.20", "0.1")),
        ("username", "run as Art" + "ur to reproduce"),
    ]
    clean = [
        'rx.bind(("0.0.0.0", port))',
        'tx.sendto(pkt, ("127.0.0.1", 4242))',
        "Copyright (c) 2026 Art" + "ur",
        "docs example uses " + ip("192.0", "2.10"),
        "py noir.py --calib-sec 3",
    ]
    ok = True
    for want, line in hostile:
        got = [n for _, n, _ in scan_text(line)]
        if want not in got:
            print(f"FAIL missed [{want}]: {line}")
            ok = False
    for line in clean:
        got = scan_text(line)
        if got:
            print(f"FAIL false positive {got[0][1]}: {line}")
            ok = False
    print("selftest:", "PASSED" if ok else "FAILED",
          f"({len(hostile)} hostile, {len(clean)} clean)")
    return 0 if ok else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--history", action="store_true")
    p.add_argument("--root", default=os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    a = p.parse_args()
    if a.selftest:
        sys.exit(run_selftest())
    if a.history:
        sys.exit(run_history(a.root))
    sys.exit(run_scan(a.root))
