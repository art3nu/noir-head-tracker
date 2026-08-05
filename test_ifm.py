"""Prove the 6DOF path carries POSITION all the way into the game layer.

Live Link Face pins translation at zero forever. The whole reason this second
source exists is to move it, so the test asserts exactly that: X/Y/Z in the
freetrack shared memory - what the game reads - must SWEEP, not sit at zero.

No phone and no paid app needed: a simulator plays the part of iFacialMocap.

    py test_ifm.py
"""
import math
import os
import struct
import subprocess
import sys
import time
import socket
import mmap

HERE = os.path.dirname(os.path.abspath(__file__))
LISTEN = 49991          # off the real port so a live session is undisturbed
RUN_S = 14.0


def simulate(stop_at):
    """Blast iFacialMocap-shaped frames with a moving head AND a moving lean."""
    sys.path.insert(0, HERE)
    import ifm
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    t0 = time.time()
    while time.time() < stop_at:
        t = time.time() - t0
        frame = ifm.pack_ifm(
            8.0 * math.sin(t * 0.5),        # pitch
            20.0 * math.sin(t * 0.8),       # yaw
            5.0 * math.sin(t * 1.1),        # roll
            0.02 * math.sin(t * 0.7),       # x metres
            0.02 * math.sin(t * 0.9),       # y
            0.05 * math.sin(t * 0.6),       # z - the lean we care about
        )
        s.sendto(frame, ("127.0.0.1", LISTEN))
        time.sleep(1 / 60)


if __name__ == "__main__":
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", os.path.join(HERE, "ifm.py"),
         "--phone-ip", "127.0.0.1", "--port", str(LISTEN),
         "--hello-port", "49992", "--zoom", "--pos-scale", "100"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        env=dict(os.environ, PYTHONUNBUFFERED="1"))
    time.sleep(1.5)

    import threading
    end = time.time() + RUN_S
    threading.Thread(target=simulate, args=(end,), daemon=True).start()
    time.sleep(2.0)

    shm = mmap.mmap(-1, 4096, "FT_SharedMem", access=mmap.ACCESS_READ)
    rows = []
    while time.time() < end:
        shm.seek(0)
        b = shm.read(64)
        rows.append(struct.unpack_from("<6f", b, 12))
        time.sleep(0.05)

    proc.terminate()
    try:
        said = proc.communicate(timeout=5)[0] or ""
    except subprocess.TimeoutExpired:
        proc.kill(); said = ""
    print("--- ifm said ---")
    print("\n".join(said.splitlines()[:4]))

    if not rows:
        print("VERDICT: FAIL - no samples"); sys.exit(1)

    names = ["yaw", "pitch", "roll", "X", "Y", "Z"]
    print("--- %d samples from the game layer ---" % len(rows))
    span = {}
    for i, nm in enumerate(names):
        col = [r[i] for r in rows]
        span[nm] = max(col) - min(col)
        unit = "deg" if i < 3 else "cm"
        print("  %-6s span %7.2f %s" % (nm, span[nm] * (57.2957795 if i < 3 else 1), unit))

    checks = {
        "rotation moves": span["yaw"] * 57.3 > 5,
        "Z MOVES - this is the zoom": span["Z"] > 1.0,
        "X moves": span["X"] > 0.5,
        "Y moves": span["Y"] > 0.5,
    }
    for k, v in checks.items():
        print(("  OK   " if v else "  FAIL ") + k)
    good = all(checks.values())
    print("\nVERDICT:", "PASS - 6DOF confirmed" if good else "FAIL")
    sys.exit(0 if good else 1)
