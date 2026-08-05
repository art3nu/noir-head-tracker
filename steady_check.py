"""Report how much the tracking wanders while the operator holds still.

Calibration subtracts a CONSTANT offset. It cannot help a reading that drifts,
and the two failures look identical from the driver's seat: the camera sits
somewhere wrong. This separates them with a number.

Read from the freetrack shared memory - the same values the game consumes -
so it measures the whole chain, not just our end of it.
"""
import mmap
import statistics as st
import struct
import sys
import time

SECONDS = 10.0

try:
    shm = mmap.mmap(-1, 4096, "FT_SharedMem", access=mmap.ACCESS_READ)
except OSError as e:
    print("  cannot read the tracking data:", e)
    sys.exit(2)

ys, ps, rs = [], [], []
ids = set()
t0 = time.time()
while time.time() - t0 < SECONDS:
    shm.seek(0)
    b = shm.read(64)
    ids.add(struct.unpack_from("<I", b, 0)[0])
    y, p, r = struct.unpack_from("<3f", b, 12)
    ys.append(y * 57.2957795)
    ps.append(p * 57.2957795)
    rs.append(r * 57.2957795)
    time.sleep(0.02)

if len(ids) < 5:
    print("  the numbers never changed - opentrack is not tracking, or the")
    print("  phone is not sending. Nothing to judge.")
    sys.exit(1)

print("  %d samples over %.0f s\n" % (len(ys), SECONDS))
worst = 0.0
for name, a in (("yaw", ys), ("pitch", ps), ("roll", rs)):
    spread = max(a) - min(a)
    worst = max(worst, spread)
    print("  %-6s  centre %+7.1f deg   wander %6.1f deg   sd %5.1f"
          % (name, st.mean(a), spread, st.pstdev(a)))

print()
if worst <= 4:
    print("  STEADY. This placement is good.")
elif worst <= 12:
    print("  USABLE but noisy. Try more light on your face, or move the phone")
    print("  more directly in front of you.")
else:
    print("  TOO NOISY to drive with (%.0f deg of wander while still)." % worst)
    print("  The phone cannot see your face well enough. Most common causes,")
    print("  in the order worth trying:")
    print("    1. the phone is off to one side - put it IN FRONT of you,")
    print("       just under or over the monitor, lens pointed at your face")
    print("    2. your face is lit from behind - put the light in front")
    print("    3. the phone is too far - about an arm's length works")

# The centre matters too: calibration should have left it near zero.
off = max(abs(st.mean(a)) for a in (ys, ps, rs))
if off > 15:
    print()
    print("  Also: the resting centre is %.0f deg off. Once the wander is under" % off)
    print("  control, run the re-centre shortcut while sitting in position.")
