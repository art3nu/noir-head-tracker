"""End-to-end proof: phone -> NoIR -> opentrack, with neither phone nor opentrack.

`--selftest` proves the packet is well formed. That is not the same as proving
the chain carries a moving head, and a stream of well-formed zeros would pass
it. This stands in for opentrack: binds the port, decodes what NoIR sends, and
asserts the angles SWEEP by the amount the simulator actually drove.

    py test_noir.py
"""
import os
import socket
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NOIR = os.path.join(HERE, "noir.py")

# Ports off the defaults so this never fights a real session on 11111/4242.
LLF_PORT, OT_PORT = 11311, 4243

# The simulator's slowest axis is pitch at 0.5 rad/s - a 12.6s period. Measure
# for less than that and half the sweep never happens; the first run of this
# harness "failed" on exactly that, and the tracker was innocent. Always suspect
# the measurement before the code.
RUN_SEC = 14.0

# What the simulator drives, in raw units, before DEG_PER_UNIT scaling.
DRIVEN = {"yaw": 0.35, "pitch": 0.20, "roll": 0.15}
DEG = 45.0


def main():
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    rx.bind(("127.0.0.1", OT_PORT))
    rx.settimeout(6.0)

    env = dict(os.environ, PYTHONUNBUFFERED="1")
    tracker = subprocess.Popen(
        [sys.executable, NOIR, "--port", str(LLF_PORT), "--to-port", str(OT_PORT),
         "--stats-sec", "999"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    time.sleep(1.0)
    sim = subprocess.Popen(
        [sys.executable, NOIR, "--simulate", "--port", str(LLF_PORT),
         "--seconds", str(RUN_SEC), "--fps", "60"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)

    rows, t0 = [], time.time()
    try:
        while time.time() - t0 < RUN_SEC + 1.0:
            try:
                data, _ = rx.recvfrom(256)
            except socket.timeout:
                break
            if len(data) == 48:
                rows.append(struct.unpack("<6d", data))
    finally:
        sim.terminate()
        tracker.terminate()
        try:
            said = tracker.communicate(timeout=5)[0] or ""
        except subprocess.TimeoutExpired:
            tracker.kill()
            said = ""

    print("--- tracker said ---")
    print("\n".join(said.splitlines()[:5]))
    print("--- %d packets of 48 bytes ---" % len(rows))
    if not rows:
        print("VERDICT: FAIL - nothing arrived")
        return 1

    span = {}
    for i, nm in enumerate(["x", "y", "z", "yaw", "pitch", "roll"]):
        col = [r[i] for r in rows]
        span[nm] = max(col) - min(col)
        print("%-6s min=%+8.3f max=%+8.3f span=%7.3f" % (nm, min(col), max(col), span[nm]))

    def near(axis, tol=0.15):
        want = DRIVEN[axis] * DEG * 2          # full peak-to-peak sweep
        return abs(span[axis] - want) <= want * tol

    checks = {
        "packets arrived (>600 in 14s)": len(rows) > 600,
        "translation stays zero (3DOF)": span["x"] == span["y"] == span["z"] == 0.0,
        "yaw sweeps %.1f deg" % (DRIVEN["yaw"] * DEG * 2): near("yaw"),
        "pitch sweeps %.1f deg" % (DRIVEN["pitch"] * DEG * 2): near("pitch"),
        "roll sweeps %.1f deg" % (DRIVEN["roll"] * DEG * 2): near("roll"),
        "axes are distinguishable": span["yaw"] > span["pitch"] > span["roll"],
    }
    for k, v in checks.items():
        print(("  OK   " if v else "  FAIL ") + k)
    good = all(checks.values())
    print("\nVERDICT:", "PASS" if good else "FAIL")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
