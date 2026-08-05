"""Install the two leak-guard hooks: pre-commit and pre-push.

Run this immediately after `git init`, BEFORE the first `git add`. `git add`
writes a blob into .git/objects permanently: a later `git reset` leaves it
dangling and still recoverable with `git log --all --oneline -g`. Cleaning up
after the fact takes
    git reflog expire --expire=now --all && git gc --prune=now
which is a thing you do not want to be learning in a hurry.

Two hooks, because they answer two different questions:

    pre-commit  is the WORKING TREE clean          - cheap, runs constantly
    pre-push    is the HISTORY clean               - the one that matters

The second exists because the first passed on a repo that was already leaking.
A session log with a real LAN address had been committed, then deleted; the
folder was clean, `git status` was clean, and the guard said "no leaks found"
while ten earlier commits still carried the blob. Deleting a file writes a new
commit on top - it removes nothing. Push is the moment private becomes public,
so that is where the history gets checked.

    py tools/install_hooks.py
"""
import os
import stat
import sys

# Finding the interpreter is not boilerplate. Hardcoding `python` looked fine
# and was worse than useless: on a machine where Python is installed as `py`
# (the normal Windows launcher), the hook failed to START, exited non-zero, and
# blocked EVERY commit - including clean ones - while never once running the
# guard. A hook that always fails looks identical to a hook that works, right up
# until the day it silently doesn't. So: try each launcher, and if none of them
# can run the guard, say so loudly rather than guessing which way to fail.
HOOK = """#!/bin/sh
# NoIR: block local machine details from entering a public repo.
for PY in py python3 python; do
    if command -v "$PY" >/dev/null 2>&1 && "$PY" -c "" >/dev/null 2>&1; then
        "$PY" tools/check_no_leaks.py && exit 0
        echo ""
        echo "commit blocked by tools/check_no_leaks.py"
        echo "fix the lines above, or narrow the rule - do not exclude the file"
        exit 1
    fi
done
echo "pre-commit: no working python found (tried py, python3, python)."
echo "the leak guard could not run, so this commit is refused."
exit 1
"""

PUSH_HOOK = """#!/bin/sh
# NoIR: a push publishes the HISTORY, not the folder. Check the history.
for PY in py python3 python; do
    if command -v "$PY" >/dev/null 2>&1 && "$PY" -c "" >/dev/null 2>&1; then
        "$PY" tools/check_no_leaks.py --history && exit 0
        echo ""
        echo "push blocked: a past commit still contains the lines above."
        echo "deleting the file does NOT help - the history has to be rewritten:"
        echo "  git filter-branch --index-filter \\\\"
        echo "      'git rm -r --cached --ignore-unmatch <path>' --prune-empty -- --all"
        echo "  git reflog expire --expire=now --all && git gc --prune=now"
        echo "and it only works while nobody has cloned or forked the repo."
        exit 1
    fi
done
echo "pre-push: no working python found (tried py, python3, python)."
echo "the history guard could not run, so this push is refused."
exit 1
"""


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    hooks = os.path.join(root, ".git", "hooks")
    if not os.path.isdir(hooks):
        print("no .git/hooks - run `git init` first", file=sys.stderr)
        return 1
    for name, body in (("pre-commit", HOOK), ("pre-push", PUSH_HOOK)):
        path = os.path.join(hooks, name)
        with open(path, "w", newline="\n", encoding="utf-8") as f:
            f.write(body)
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
        print("installed:", os.path.relpath(path, root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
