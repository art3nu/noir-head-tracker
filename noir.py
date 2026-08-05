"""
NoIR - head tracking for games from an iPhone, with no infrared hardware.

Live Link Face (Epic's free iOS app) streams ARKit face data over UDP. Buried in
that stream, past the 52 blend shapes, are three numbers nobody in the flight-sim
world seems to have noticed: head yaw, pitch and roll. This reads them and
re-speaks them as an opentrack "UDP over network" packet, which opentrack relays
to any game that speaks TrackIR or FreeTrack - American Truck Simulator, ETS2,
DCS, MSFS.

The result is a head tracker that costs nothing, needs no IR camera, no clip on
your headset, and no app you have to build in Xcode first.

WHAT THIS IS NOT: 3DOF, not 6DOF. Live Link Face sends head ROTATION only, never
head POSITION. Leaning in to read the dashboard, or peeking around a pillar, is
the thing a real TrackIR still buys that this does not. Said plainly here because
finding it out after an evening of setup is worse.

Usage:
    py noir.py --selftest      # wire format and packet layout, no network
    py noir.py --simulate      # pretend to be the phone (run in a second window)
    py noir.py                 # the tracker itself
    py noir.py --dump          # print the first real packet as hex
    py noir.py --calib-sec 3   # learn your resting pose first (recommended)

On the phone: Live Link Face -> Settings -> Live Link -> Add Target -> this PC's
IP. Keep Capture Mode on ARKit; MetaHuman Animator streams something else.

In opentrack: Input = "UDP over network" (port 4242), Output = "freetrack 2.0
Enhanced". If an axis runs backwards, tick Invert for it in Mapping - that is
the intended fix, see build_opentrack().
"""
import argparse
import json
import math
import os
import socket
import struct
import sys
import time
from collections import deque

LISTEN_PORT = 11111
OPENTRACK_ADDR = ("127.0.0.1", 4242)

# A heartbeat, because downstream nobody can tell a live channel from a dead one.
#
# opentrack keeps incrementing DataID in FT_SharedMem whether or not anything is
# feeding it, and holds the last pose forever when the phone goes quiet. So a
# dead phone reads as a PERFECTLY STEADY head - which is not merely wrong, it
# scores better on a noise check than the best possible setup. The setup wizard
# awarded a stopped phone "GOOD (0 deg). This placement works."
#
# Nothing readable downstream distinguishes the two, so the tracker has to say
# so itself. Only counts and times go in the file: the phone's address is
# exactly what must never be written to disk here (see .gitignore).
STATUS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "status.json")
STATUS_EVERY = 0.25

# Where the tuning lives between runs.
#
# There are four ways to start this - START.bat, CENTER.bat, SENSITIVITY.bat and
# the setup wizard - and each used to pass its own subset of flags, so every one
# silently threw away what the others had set. Re-centring reset the sensitivity
# to 1. Tuning the sensitivity dropped the pitch settings. Nothing survived a
# reboot. From the driver's seat that reads as "it keeps un-fixing itself".
#
# One file, loaded as argparse DEFAULTS so an explicit flag still wins.
SETTINGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "settings.json")
SAVED_KEYS = ("gain", "expo", "pitch_gain", "pitch_down", "deadzone",
              "flip_yaw", "flip_pitch", "flip_roll", "deg", "limit")

# Live Link Face sends head rotation as a normalised -1..1 value. What that maps
# to in degrees is NOT reliably documented anywhere: the one source claiming
# +-90 deg was flagged as weak, and the only public relay uses 45 with no
# explanation. 45 is the conservative default. The range printed every
# --stats-sec is the honest way to settle it - measure yourself, then set
# --deg to what your own head actually does.
DEG_PER_UNIT = 45.0

# Fixed by Unreal's EARFaceBlendShape enum: the first 52 are ARKit in Apple's
# order, then HeadYaw/Pitch/Roll, then the six eye angles. These three indices
# are the entire reason this program exists.
N_ARKIT = 52
HEAD_YAW, HEAD_PITCH, HEAD_ROLL = 52, 53, 54

# Per-axis sign, yaw/pitch/roll. Measured in a cab, not derived: with the phone
# in front of the operator these make "head right" turn the view right and
# "look up" look up. Override per axis with --flip-*.
SIGNS = (-1.0, +1.0, +1.0)


# --------------------------------------------------------------------------- parse
#
# The Live Link packet header is described two incompatible ways in the wild.
# Rather than betting on one, try both and keep whichever yields a sane curve
# count with an exactly-matching tail. If both fail, scan for the count byte.
# A silent `return None` here reads to the user as "tracking doesn't work", so
# every rejection path is deliberate rather than accidental.

def _try_layout_a(buf):
    """uint8 version | int32-BE len+deviceId | int32-BE len+subject | 16B time | uint8 n | n floats"""
    if len(buf) < 30 or buf[0] != 6:
        return None
    off = 1
    dev_len = struct.unpack_from(">i", buf, off)[0]
    off += 4
    if not (0 <= dev_len <= 64) or off + dev_len + 4 > len(buf):
        return None
    device = buf[off:off + dev_len]
    off += dev_len
    name_len = struct.unpack_from(">i", buf, off)[0]
    off += 4
    if not (0 <= name_len <= 64) or off + name_len + 17 > len(buf):
        return None
    subject = buf[off:off + name_len]
    off += name_len + 16                      # skip FFrameTime + FFrameRate
    return _finish(buf, off, subject, device, "A")


def _try_layout_b(buf):
    """int32-LE version | 37B uuid | int32-BE len+subject | 16B time | uint8 n | n floats"""
    if len(buf) < 62:
        return None
    if struct.unpack_from("<i", buf, 0)[0] != 6:
        return None
    device = buf[4:41]
    name_len = struct.unpack_from(">i", buf, 41)[0]
    off = 45
    if not (0 <= name_len <= 64) or off + name_len + 17 > len(buf):
        return None
    subject = buf[off:off + name_len]
    off += name_len + 16
    return _finish(buf, off, subject, device, "B")


def _finish(buf, off, subject, device, layout):
    count = buf[off]
    off += 1
    if not (N_ARKIT <= count <= 61):
        return None
    if len(buf) - off != count * 4:           # exact fit, no guessing
        return None
    vals = list(struct.unpack_from(">%df" % count, buf, off))
    vals += [0.0] * (61 - len(vals))
    return {"subject": subject.decode("utf-8", "replace"),
            "device": device.decode("utf-8", "replace").strip("\x00"),
            "values": vals, "layout": layout, "count": count}


def _try_scan(buf):
    """Last resort: find a count byte whose tail length matches exactly."""
    for off in range(8, min(len(buf), 200)):
        count = buf[off]
        if N_ARKIT <= count <= 61 and len(buf) - off - 1 == count * 4:
            vals = list(struct.unpack_from(">%df" % count, buf, off + 1))
            if all(-4.0 <= v <= 4.0 for v in vals):   # sane float range
                vals += [0.0] * (61 - len(vals))
                return {"subject": "?", "device": "?", "values": vals,
                        "layout": "scan@%d" % off, "count": count}
    return None


def parse_livelink(buf):
    for fn in (_try_layout_a, _try_layout_b, _try_scan):
        got = fn(buf)
        if got:
            return got
    return None


# --------------------------------------------------------------------------- emit

# A comfortable head turn while still reading the screen. Used as the pivot for
# --gain and --expo so both knobs mean something physical instead of being
# abstract multipliers.
REF_DEG = 30.0


def shape(deg_val, gain, expo, ref=REF_DEG, deadzone=0.0, extra_neg=1.0):
    """Amplify head movement into camera movement.

    A monitor is not a windscreen: the operator cannot turn 90 degrees and keep
    reading it. So a small real turn has to become a large in-game one, which
    is what `gain` does. `expo` decides WHERE that gain lives - above 1 keeps
    the centre calm and saves the reach for the edges, which matters because
    the tracking itself wanders a few degrees at rest and a hot centre turns
    that wander into a twitching camera.

    gain=1, expo=1 is the identity, so old behaviour is unchanged by default.
    """
    # Deadzone first: the tracking wanders a few degrees at rest, and gain
    # multiplies that wander as faithfully as it multiplies a real turn. A
    # couple of degrees of nothing is cheaper than a twitching camera.
    if deadzone > 0.0:
        a = abs(deg_val)
        if a <= deadzone:
            return 0.0
        deg_val = math.copysign(a - deadzone, deg_val)

    if deg_val == 0.0:
        return 0.0
    sign = 1.0 if deg_val > 0 else -1.0
    # extra_neg exists for pitch: a head tips DOWN far less comfortably than it
    # tips up, and ARKit reports less of it, so the down half needs its own
    # multiplier or the dashboard stays out of reach.
    g = gain * (extra_neg if deg_val < 0 else 1.0)
    if g == 1.0 and expo == 1.0:
        return deg_val
    x = abs(deg_val) / ref
    return sign * ref * g * (x ** expo)


def soft_limit(deg, limit):
    """Compress large angles smoothly. Linear near zero, easing toward `limit`."""
    if limit <= 0:
        return deg
    return limit * math.tanh(deg / limit)


def build_opentrack(v, deg=DEG_PER_UNIT, neutral=None, limit=0.0, signs=None,
                    gain=1.0, expo=1.0, gains=None, expos=None,
                    deadzones=(0.0, 0.0, 0.0), pitch_down=1.0):
    """opentrack "UDP over network" frame: 6 float64, 48 bytes, no header.

    FIELD ORDER IS x, y, z, yaw, pitch, roll - TRANSLATION FIRST. The hosted
    docs and most forum posts print it the other way round (angles first). That
    layout belongs to opentrack's UDP *output*; the input tracker is the
    opposite. Ground truth is opentrack's tracker-udp/ftnoir_tracker_udp.cpp,
    where the six doubles land in the pose array unchanged and rotation is read
    from index 3 (`Yaw + i`), so 0..2 must be translation.

    Get this backwards and nothing errors - opentrack's octopus simply never
    moves, which reads as "this program is broken". Hence the self-test that
    pins the angles to indices 3..5.

    Byte order is the host's. Little-endian is written explicitly because the
    supported platform is Windows on x86, and '=' would silently mean something
    else the day someone tries this on an ARM box.

    Translation is always zero: Live Link Face carries no head position. 3DOF.

    SIGNS. The defaults below are not a guess; they were settled in a truck cab
    on 2026-08-04 with the phone in the documented place - in front of the
    operator, lens on the face. With the first-written signs, turning the head
    right swung the camera left and looking up looked down. Both are flipped
    here, so a fresh install points the right way.

    Change them with --flip-yaw / --flip-pitch / --flip-roll if your phone sits
    somewhere unusual (upside down in a clamp, off to one side). opentrack of
    this version has no per-axis Invert checkbox to fall back on - the main
    window offers only Mirror - so the sign has to live here.
    """
    if signs is None:
        signs = SIGNS
    yaw, pitch, roll = v[HEAD_YAW], v[HEAD_PITCH], v[HEAD_ROLL]
    if neutral:
        yaw -= neutral[0]
        pitch -= neutral[1]
        roll -= neutral[2]
    gy, gp, gr = gains if gains else (gain, gain, gain)
    ey, ep, er = expos if expos else (expo, expo, expo)
    ang = [shape(signs[0] * yaw * deg, gy, ey, deadzone=deadzones[0]),
           shape(signs[1] * pitch * deg, gp, ep, deadzone=deadzones[1],
                 extra_neg=pitch_down),
           shape(signs[2] * roll * deg, gr, er, deadzone=deadzones[2])]
    # Off by default. opentrack has its own curve editor, and that is where the
    # operator is supposed to shape the response - amplifying or compressing in
    # two places at once is how people end up with a camera that snaps and no
    # idea which knob did it.
    if limit > 0:
        ang = [soft_limit(a, limit) for a in ang]
    return struct.pack("<6d", 0.0, 0.0, 0.0, *ang)


def pack_livelink(vals, layout="A", subject=b"iPhone",
                  device=b"11111111-2222-3333-4444-555555555555"):
    """Build a packet the way the phone would - used by --simulate and --selftest."""
    body = struct.pack(">ifii", 1234, 0.5, 60, 1) + bytes([61]) + struct.pack(">61f", *vals)
    if layout == "A":
        return (bytes([6]) + struct.pack(">i", len(device)) + device +
                struct.pack(">i", len(subject)) + subject + body)
    uuid37 = (device + b"\x00" * 37)[:37]
    return struct.pack("<i", 6) + uuid37 + struct.pack(">i", len(subject)) + subject + body


# --------------------------------------------------------------------------- modes

def run_tracker(args):
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        rx.bind(("0.0.0.0", args.port))
    except OSError as e:
        print(f"cannot bind UDP {args.port}: {e}", file=sys.stderr)
        return 2
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dest = (args.to_host, args.to_port)

    print(f"NoIR up: UDP {args.port} (Live Link Face) -> {dest[0]}:{dest[1]} (opentrack)")
    print(f"  opentrack: Input = 'UDP over network' port {dest[1]}, "
          f"Output = 'freetrack 2.0 Enhanced'")
    print("  rotation only - Live Link Face sends no head position (3DOF, not 6DOF)")
    if args.calib_sec <= 0:
        print("  tip: --calib-sec 3 while sitting straight, or the game camera "
              "rests wherever you happened to be looking")
    print("waiting for the phone... add this PC as a Target in Live Link Face",
          flush=True)

    n = bad = 0
    seen = set()
    t0 = time.time()
    last = t0
    last_stats = t0
    # The heartbeat starts life STALE on purpose: between launching the tracker
    # and the phone's first packet there is a real gap, and during it the honest
    # answer is "no phone yet", not "fine".
    t_start = t0
    last_status = 0.0
    n_status = 0
    try:
        os.remove(STATUS_FILE)
    except OSError:
        pass

    # Resting pose, measured from real data rather than assumed to be zero.
    calib_buf = []
    neutral = None
    calibrated_at = None
    # Rolling window of raw values, so the true range can be REPORTED instead of
    # guessed. This is what settles the degrees-per-unit question.
    # "t" rides along so the stats window can be reported from real
    # timestamps. Deriving it as len//60 assumed the phone runs at exactly
    # 60 fps and mislabels the window the moment it does not.
    hist = {"yaw": deque(maxlen=1800), "pitch": deque(maxlen=1800),
            "roll": deque(maxlen=1800), "t": deque(maxlen=1800)}

    def pct(seq, p):
        if not seq:
            return 0.0
        s = sorted(seq)
        return s[min(len(s) - 1, int(len(s) * p))]

    n_last = 0

    while True:
        try:
            data, addr = rx.recvfrom(4096)
        except KeyboardInterrupt:
            break
        got = parse_livelink(data)
        if got is None:
            # One malformed datagram must never take the tracker down. The port
            # has to be open to the whole LAN for the phone to reach it, which
            # means anything on the network can send it garbage.
            bad += 1
            if bad in (1, 50):
                print(f"unparsed packet from {addr[0]}, {len(data)} bytes; "
                      f"head={data[:24].hex()}", flush=True)
            continue

        # Announce every new sender, not just the first: while testing, the
        # simulator speaks from 127.0.0.1, and a phone arriving later on a LAN
        # address would otherwise go unnoticed.
        if addr[0] not in seen:
            seen.add(addr[0])
            who = "SIMULATOR" if addr[0].startswith("127.") else "PHONE"
            print(f"{who} CONNECTED: {addr[0]}  subject={got['subject']!r}  "
                  f"layout={got['layout']}  curves={got['count']}", flush=True)
            # Only promise the calibration that is actually about to happen.
            # This printed unconditionally for every new sender while the
            # measurement runs ONCE, for the first sender ever seen. A second
            # device joining was told "hold still, measuring your neutral pose"
            # and then silently kept the first one's - the operator sits up
            # straight, obeys, and is calibrated to somebody else's pose.
            # Caught when the simulator connected first in a test and the real
            # phone inherited its neutral, 24 degrees out in pitch.
            if args.calib_sec > 0 and neutral is None:
                print(f"hold still and look straight ahead - measuring your "
                      f"neutral pose for {args.calib_sec:.0f}s", flush=True)
            elif args.calib_sec > 0:
                print("using the neutral pose measured earlier - run CENTER.bat "
                      "to learn it again from this device", flush=True)

        v = got["values"]
        now = time.time()

        if args.calib_sec > 0 and neutral is None:
            calib_buf.append((v[HEAD_YAW], v[HEAD_PITCH], v[HEAD_ROLL]))
            if calibrated_at is None:
                calibrated_at = now + args.calib_sec
            elif now >= calibrated_at:
                # Median, not mean: one glance away must not skew the rest pose.
                neutral = tuple(pct([c[i] for c in calib_buf], 0.5) for i in range(3))
                print("neutral pose: yaw=%+.3f pitch=%+.3f roll=%+.3f "
                      "(subtracted from now on)" % neutral, flush=True)

        hist["yaw"].append(abs(v[HEAD_YAW] - (neutral[0] if neutral else 0.0)))
        hist["pitch"].append(abs(v[HEAD_PITCH] - (neutral[1] if neutral else 0.0)))
        hist["roll"].append(abs(v[HEAD_ROLL] - (neutral[2] if neutral else 0.0)))

        tx.sendto(build_opentrack(v, args.deg, neutral, args.limit, args.signs,
                                  args.gain, args.expo, args.gains, args.expos,
                                  args.deadzones, args.pitch_down), dest)
        n += 1
        hist["t"].append(now)

        if now - last_status >= STATUS_EVERY:
            span = max(now - last_status, 1e-6)
            write_status(n, (n - n_status) / span, neutral is not None, t_start)
            last_status, n_status = now, n

        if now - last >= 3.0:
            # Rate over THIS interval, not since the first frame. A cumulative
            # average is dragged down by every pause - put the phone face-down
            # for a minute and a healthy 60 fps stream reads 46. Measured that
            # way during the audit and it looked like a fault. What the operator
            # needs is "is it flowing right now".
            span = max(now - last, 1e-6)
            print(f"{n:6d} frames  {(n-n_last)/span:5.1f}/s   "
                  f"yaw={v[HEAD_YAW]:+.2f} pitch={v[HEAD_PITCH]:+.2f} "
                  f"roll={v[HEAD_ROLL]:+.2f}", flush=True)
            last = now
            n_last = n

        if now - last_stats >= args.stats_sec and len(hist["yaw"]) > 120:
            window_s = hist["t"][-1] - hist["t"][0] if len(hist["t"]) > 1 else 0.0
            print("  range over last %.0fs (%d samples) - raw units | at %.0f deg/unit:"
                  % (window_s, len(hist["yaw"]), args.deg), flush=True)
            for k in ("yaw", "pitch", "roll"):
                p50, p95, mx = pct(hist[k], 0.5), pct(hist[k], 0.95), max(hist[k])
                print("    %-5s p50=%.2f p95=%.2f max=%.2f  ->  %4.1f / %4.1f / %4.1f deg"
                      % (k, p50, p95, mx, p50 * args.deg, p95 * args.deg,
                         mx * args.deg), flush=True)
            last_stats = now
    return 0


def write_status(frames, rate, calibrated, started):
    """Publish 'the phone is still talking to me' where other tools can see it.

    Written via a temp file and os.replace so a reader never catches a half
    written file - the wizard polls this twice a second and a torn read would
    show up as a spurious "phone stopped".
    """
    try:
        tmp = STATUS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"frames": frames, "rate": round(rate, 1),
                       "calibrated": bool(calibrated),
                       "wall": time.time(),
                       "uptime_s": round(time.time() - started, 1)}, f)
        os.replace(tmp, STATUS_FILE)
    except OSError:
        # A status file that cannot be written must never stop the tracking.
        pass


def read_status(path=STATUS_FILE, max_age=2.0):
    """(state, detail) for anything that needs to know if the phone is live.

    state is one of: 'no-tracker', 'stale', 'live'. Kept here rather than in the
    wizard so every tool answers the question the same way.
    """
    try:
        with open(path, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        return "no-tracker", {}
    age = time.time() - s.get("wall", 0)
    if age > max_age:
        s["age_s"] = round(age, 1)
        return "stale", s
    return "live", s


def load_settings(path=SETTINGS_FILE):
    """Saved tuning, or {} - a missing or broken file must never block startup."""
    try:
        with open(path, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: s[k] for k in SAVED_KEYS if k in s}


def save_settings(args, path=SETTINGS_FILE):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({k: getattr(args, k) for k in SAVED_KEYS}, f, indent=2)
        return True
    except OSError:
        return False


def run_simulate(args):
    """Pretend to be the iPhone so the rest of the chain can be tested.

    The periods here are deliberately slow and DIFFERENT per axis, so a test
    can tell the axes apart. Anyone measuring against this must sample for
    longer than the slowest period (pitch, 12.6s) - measuring a shorter window
    reports half the sweep and looks exactly like a bug in the tracker.
    """
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dest = (args.sim_host, args.port)
    print(f"simulating a phone -> {dest[0]}:{dest[1]} at {args.fps} fps, "
          f"layout {args.layout}, {args.seconds:.0f}s")
    t0 = time.time()
    n = 0
    while time.time() - t0 < args.seconds:
        t = time.time() - t0
        vals = [0.0] * 61
        vals[HEAD_YAW] = 0.35 * math.sin(t * 0.8)     # period  7.9s
        vals[HEAD_PITCH] = 0.20 * math.sin(t * 0.5)   # period 12.6s
        vals[HEAD_ROLL] = 0.15 * math.sin(t * 1.1)    # period  5.7s
        tx.sendto(pack_livelink(vals, args.layout), dest)
        n += 1
        time.sleep(1.0 / args.fps)
    print(f"sent {n} packets")
    return 0


def run_dump(args):
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    rx.bind(("0.0.0.0", args.port))
    rx.settimeout(args.seconds)
    print(f"listening on UDP {args.port} for {args.seconds:.0f}s - start the phone now")
    try:
        data, addr = rx.recvfrom(4096)
    except socket.timeout:
        print("nothing arrived. check: same Wi-Fi, this PC's IP in Live Link "
              "Face, Windows Firewall not blocking python")
        return 1
    print(f"from {addr[0]}:{addr[1]}, {len(data)} bytes")
    print("hex:", data.hex())
    got = parse_livelink(data)
    print("parsed:", "NO" if got is None else
          f"layout {got['layout']}, subject {got['subject']!r}, {got['count']} curves")
    if got:
        print("head yaw/pitch/roll:", [round(got["values"][i], 3)
                                       for i in (HEAD_YAW, HEAD_PITCH, HEAD_ROLL)])
    return 0


def run_selftest():
    ok = True
    for layout in ("A", "B"):
        vals = [0.0] * 61
        vals[HEAD_YAW] = 0.25
        pkt = pack_livelink(vals, layout)
        got = parse_livelink(pkt)
        if got is None:
            print(f"FAIL layout {layout}: not parsed ({len(pkt)} bytes)")
            ok = False
            continue
        if got["layout"] != layout:
            print(f"note: layout {layout} packet parsed as {got['layout']}")
        round_trip = abs(got["values"][HEAD_YAW] - 0.25) < 1e-6
        print(f"layout {layout}: {len(pkt)} bytes -> "
              f"{'OK' if round_trip else 'FAIL yaw did not survive'}")
        ok = ok and round_trip

    # A truncated or foreign packet must be rejected, not half-parsed. The
    # listening port is reachable by anything on the LAN.
    junk_ok = True
    for junk in (b"", b"\x06", b"hello world", bytes(400), b"\xff" * 312):
        if parse_livelink(junk) is not None:
            print(f"FAIL: junk accepted ({len(junk)} bytes)")
            junk_ok = False
    print("garbage rejected:", "OK" if junk_ok else "FAIL")
    ok = ok and junk_ok

    # The opentrack packet. FIELD ORDER is the point of this block: it is the
    # one mistake here that produces no error message, only a game that ignores
    # you. Asserting the angles land at 3..5 pins it against the public docs,
    # which say the opposite.
    ov = [0.0] * 61
    ov[HEAD_YAW], ov[HEAD_PITCH], ov[HEAD_ROLL] = 0.5, 0.25, -0.125
    pkt = build_opentrack(ov, deg=10.0, neutral=(0.1, 0.0, 0.0))
    x, y, z, yaw, pitch, roll = struct.unpack("<6d", pkt)
    wide = struct.unpack("<6d", build_opentrack(ov, deg=1000.0))
    capped = struct.unpack("<6d", build_opentrack(ov, deg=1000.0, limit=20.0))
    checks = {
        "48 bytes": len(pkt) == 48,
        "translation zero (no head position in Live Link)": (x, y, z) == (0.0, 0.0, 0.0),
        "angles at indices 3..5, not 0..2": (yaw, pitch, roll) != (0.0, 0.0, 0.0),
        "yaw negated: -(0.50-0.10)*10": abs(yaw - (-4.0)) < 1e-9,
        "pitch positive: +0.25*10": abs(pitch - 2.5) < 1e-9,
        "roll positive: -0.125*10": abs(roll - (-1.25)) < 1e-9,
        "--flip-yaw reverses it": abs(struct.unpack("<6d", build_opentrack(
            ov, deg=10.0, neutral=(0.1, 0.0, 0.0), signs=(1.0, 1.0, 1.0)))[3] - 4.0) < 1e-9,
        "no soft limit by default": abs(abs(wide[3]) - 500.0) < 1e-9,
        "--limit caps": abs(capped[3]) <= 20.0 + 1e-9,
        "soft limit linear near zero": abs(soft_limit(5.0, 50.0) - 5.0) < 0.1,
        "soft limit symmetric": soft_limit(-30.0, 50.0) == -soft_limit(30.0, 50.0),
        "gain/expo default is identity": abs(shape(12.0, 1.0, 1.0) - 12.0) < 1e-9,
        "gain 3 triples": abs(shape(10.0, 3.0, 1.0) - 30.0) < 1e-9,
        "expo>1 calms the centre": shape(3.0, 3.0, 1.6) < shape(3.0, 3.0, 1.0),
        "expo>1 still reaches at the edge": shape(30.0, 3.0, 1.6) > 30.0,
        "shaping is symmetric": abs(shape(-9.0, 2.5, 1.4) + shape(9.0, 2.5, 1.4)) < 1e-9,
        "deadzone silences small wander": shape(1.2, 4.0, 1.5, deadzone=1.5) == 0.0,
        "deadzone lets a real turn through": shape(12.0, 4.0, 1.5, deadzone=1.5) > 5.0,
        "pitch-down reaches further": abs(shape(-10.0, 3.0, 1.0, extra_neg=2.0)) >
                                      abs(shape(10.0, 3.0, 1.0, extra_neg=2.0)),
        "pitch-down leaves up alone": abs(shape(10.0, 3.0, 1.0, extra_neg=2.0) -
                                          shape(10.0, 3.0, 1.0)) < 1e-9,
    }
    bad = [k for k, v in checks.items() if not v]
    print("opentrack packet:", "OK" if not bad else "FAIL " + str(bad))
    ok = ok and not bad

    print("\nSELFTEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


def main():
    p = argparse.ArgumentParser(
        description="Head tracking for games from an iPhone, via opentrack.")
    p.add_argument("--port", type=int, default=LISTEN_PORT,
                   help="UDP port Live Link Face sends to (default %(default)s)")
    p.add_argument("--to-host", default=OPENTRACK_ADDR[0])
    p.add_argument("--to-port", type=int, default=OPENTRACK_ADDR[1],
                   help="opentrack's 'UDP over network' port (default %(default)s)")
    p.add_argument("--deg", type=float, default=DEG_PER_UNIT,
                   help="degrees per raw unit (default %(default)s); shape the "
                        "response in opentrack's curve editor, not here")
    p.add_argument("--gain", type=float, default=1.0,
                   help="how much further the camera turns than your head "
                        "(1 = same, 3 = three times). Small monitor? try 3")
    p.add_argument("--expo", type=float, default=1.0,
                   help="where the gain lives: 1 = evenly, above 1 keeps the "
                        "centre calm and saves the reach for big turns. try 1.5")
    p.add_argument("--pitch-gain", type=float, default=None,
                   help="override --gain for up/down only. ARKit reports far "
                        "less pitch than yaw, so this usually wants to be higher")
    p.add_argument("--pitch-down", type=float, default=1.0,
                   help="extra multiplier for looking DOWN only. A head tips "
                        "down less comfortably than up; 1.5-2 reaches the dash")
    p.add_argument("--deadzone", type=float, default=0.0,
                   help="degrees of head movement to ignore, kills the wander "
                        "that gain would otherwise amplify. try 1.5")
    p.add_argument("--flip-yaw", action="store_true",
                   help="reverse left/right if your phone is placed unusually")
    p.add_argument("--flip-pitch", action="store_true", help="reverse up/down")
    p.add_argument("--flip-roll", action="store_true", help="reverse head tilt")
    p.add_argument("--limit", type=float, default=0.0,
                   help="soft-limit angles at this many degrees; 0 = off, which "
                        "is what you want unless a game clamps badly")
    p.add_argument("--calib-sec", type=float, default=0.0,
                   help="seconds of stillness used to learn your resting pose; "
                        "run it while sitting straight. 0 = off")
    p.add_argument("--stats-sec", type=float, default=15.0,
                   help="how often to print the measured movement range")
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--simulate", action="store_true")
    p.add_argument("--dump", action="store_true")
    p.add_argument("--sim-host", default="127.0.0.1")
    p.add_argument("--layout", default="A", choices=["A", "B"])
    p.add_argument("--fps", type=float, default=60.0)
    p.add_argument("--seconds", type=float, default=30.0)
    p.add_argument("--save", action="store_true",
                   help="remember this tuning, so every shortcut uses it")
    p.add_argument("--no-settings", action="store_true",
                   help="ignore the saved tuning for this run")

    # Saved tuning becomes the DEFAULTS, so an explicit flag still overrides it
    # and --help keeps showing what is really in force.
    saved = {} if "--no-settings" in sys.argv else load_settings()
    if saved:
        p.set_defaults(**saved)
    a = p.parse_args()
    a.settings_loaded = bool(saved)

    a.gains = (a.gain, a.pitch_gain if a.pitch_gain is not None else a.gain, a.gain)
    a.expos = (a.expo, a.expo, a.expo)
    a.deadzones = (a.deadzone, a.deadzone, a.deadzone)
    a.signs = (SIGNS[0] * (-1 if a.flip_yaw else 1),
               SIGNS[1] * (-1 if a.flip_pitch else 1),
               SIGNS[2] * (-1 if a.flip_roll else 1))

    if a.selftest:
        return run_selftest()
    if a.simulate:
        return run_simulate(a)
    if a.dump:
        return run_dump(a)
    if a.save:
        print("saved this tuning:" if save_settings(a) else
              "could not write settings - running anyway")
        for k in SAVED_KEYS:
            print(f"    {k.replace('_', '-'):<11} {getattr(a, k)}")
    elif a.settings_loaded:
        print(f"using your saved tuning: gain={a.gain} expo={a.expo} "
              f"pitch-gain={a.gains[1]} pitch-down={a.pitch_down} "
              f"deadzone={a.deadzone}")
    return run_tracker(a)


if __name__ == "__main__":
    sys.exit(main())
