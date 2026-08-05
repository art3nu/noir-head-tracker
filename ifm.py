"""iFacialMocap source - the 6DOF path. Head POSITION as well as rotation.

Live Link Face carries no head position: its packet is exactly 61 floats and
the byte count leaves no room for more (verified against a real phone, 312
bytes for 52 blend shapes + head yaw/pitch/roll + six eye angles). So leaning
toward the dashboard cannot work from that app, no matter what we write.

iFacialMocap sends the same ARKit data in a text protocol that DOES carry
position:

    shape-value|shape-value|...|=head#rx,ry,rz,px,py,pz|rightEye#x,y,z|leftEye#x,y,z|

Field order inside =head# is (pitch, yaw, roll, posX, posY, posZ). That is not
guessed from the vendor page: it is what this project's own working
Warudo bridge emits, and Warudo accepts it.

The phone only streams after it is asked. Send the magic string below to the
phone on UDP 49983 and it replies at 60 fps to our 49983. It stops if nobody
keeps asking, so the handshake repeats.

    py ifm.py --phone-ip 192.0.2.10           # stream to opentrack
    py ifm.py --phone-ip 192.0.2.10 --dump    # show one parsed frame
    py ifm.py --selftest                      # parser only, no phone
"""
import argparse
import socket
import sys
import time

HELLO = b"iFacialMocap_sahuasouryya9218sauhuiayeta91555dy3719"
PORT = 49983


def parse_ifm(buf):
    """Pull head rotation and position out of one iFacialMocap frame.

    Returns (pitch, yaw, roll, px, py, pz) in the app's own units, or None.
    Rejects rather than half-parses: a frame without a well-formed =head#
    block is worthless to us, and guessing would put a plausible-looking wrong
    number into a game.
    """
    try:
        text = buf.decode("utf-8", "replace")
    except Exception:
        return None
    for tok in text.split("|"):
        if not tok.startswith("=head#"):
            continue
        nums = tok[len("=head#"):].split(",")
        if len(nums) < 6:
            return None
        try:
            vals = [float(n) for n in nums[:6]]
        except ValueError:
            return None
        # ARKit face tracking never legitimately reports these magnitudes;
        # anything past them means we are reading a different protocol.
        if any(abs(x) > 1e4 for x in vals):
            return None
        return tuple(vals)
    return None


def pack_ifm(pitch, yaw, roll, px, py, pz, shapes=52):
    """Build a frame the app would send. Used by --selftest and --simulate."""
    parts = ["shape%d-0" % i for i in range(shapes)]
    parts.append("=head#%.4f,%.4f,%.4f,%.4f,%.4f,%.4f" % (pitch, yaw, roll, px, py, pz))
    parts.append("rightEye#0.0,0.0,0.0")
    parts.append("leftEye#0.0,0.0,0.0")
    return ("|".join(parts) + "|").encode("utf-8")


def run(args):
    sys.path.insert(0, __file__.rsplit("\\", 1)[0])
    import noir

    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        rx.bind(("0.0.0.0", args.port))
    except OSError as e:
        print(f"cannot bind UDP {args.port}: {e}", file=sys.stderr)
        return 2
    rx.settimeout(1.0)
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dest = (args.to_host, args.to_port)

    print(f"iFacialMocap source: asking {args.phone_ip}:{args.port} to stream")
    print(f"  -> {dest[0]}:{dest[1]} (opentrack)   6DOF: rotation AND position")
    if args.calib_sec > 0:
        print(f"  will learn your resting pose over {args.calib_sec:.0f}s once frames arrive")

    hello_port = args.hello_port or args.port
    last_hello = 0.0
    n = bad = 0
    t_last = time.time()
    n_last = 0
    neutral = None
    calib = []
    calib_until = None

    while True:
        # The phone forgets us if we stop asking.
        now = time.time()
        if now - last_hello > 2.0:
            tx.sendto(HELLO, (args.phone_ip, hello_port))
            last_hello = now

        try:
            data, addr = rx.recvfrom(8192)
        except socket.timeout:
            if n == 0 and now - last_hello < 0.1:
                print("  waiting for the phone... is iFacialMocap open and "
                      "on the same Wi-Fi?", flush=True)
            continue
        except KeyboardInterrupt:
            break

        got = parse_ifm(data)
        if got is None:
            bad += 1
            if bad in (1, 100):
                print(f"  unparsed frame from {addr[0]}, {len(data)} bytes",
                      flush=True)
            continue
        pitch, yaw, roll, px, py, pz = got
        n += 1

        if args.calib_sec > 0 and neutral is None:
            calib.append(got)
            if calib_until is None:
                calib_until = now + args.calib_sec
                print("  hold still and look straight ahead...", flush=True)
            elif now >= calib_until:
                mid = len(calib) // 2
                neutral = tuple(sorted(c[i] for c in calib)[mid] for i in range(6))
                print("  neutral: rot %.1f/%.1f/%.1f  pos %.3f/%.3f/%.3f"
                      % neutral, flush=True)

        if neutral:
            pitch -= neutral[0]; yaw -= neutral[1]; roll -= neutral[2]
            px -= neutral[3];    py -= neutral[4];  pz -= neutral[5]

        # Rotation: reuse noir's shaping and signs so both sources feel the
        # same and there is one place to fix a direction.
        ry = noir.shape(noir.SIGNS[0] * yaw, args.gain, args.expo)
        rp = noir.shape(noir.SIGNS[1] * pitch, args.gain, args.expo)
        rr = noir.shape(noir.SIGNS[2] * roll, args.gain, args.expo)

        # Translation. opentrack wants centimetres. The app's own unit is NOT
        # documented, so --pos-scale exists and the honest default is 1.0 with
        # the measured range printed below - set it from what you see rather
        # than from what someone guessed.
        tx_cm = px * args.pos_scale * args.pos_gain
        ty_cm = py * args.pos_scale * args.pos_gain
        tz_cm = pz * args.pos_scale * args.pos_gain
        if not args.zoom:
            tx_cm = ty_cm = tz_cm = 0.0

        import struct
        tx.sendto(struct.pack("<6d", tx_cm, ty_cm, tz_cm, ry, rp, rr), dest)

        if now - t_last >= 3.0:
            span = max(now - t_last, 1e-6)
            print("%6d frames  %5.1f/s   rot %+6.1f %+6.1f %+6.1f   "
                  "pos %+7.3f %+7.3f %+7.3f"
                  % (n, (n - n_last) / span, yaw, pitch, roll, px, py, pz),
                  flush=True)
            t_last = now
            n_last = n
    return 0


def selftest():
    ok = True
    frame = pack_ifm(-3.5, 12.25, 0.75, 0.01, -0.02, 0.33)
    got = parse_ifm(frame)
    checks = {
        "round trip": got is not None and all(
            abs(a - b) < 1e-3 for a, b in zip(got, (-3.5, 12.25, 0.75, 0.01, -0.02, 0.33))),
        "position survives": got is not None and abs(got[5] - 0.33) < 1e-3,
        "no =head# rejected": parse_ifm(b"a-1|b-2|rightEye#0,0,0|") is None,
        "short =head# rejected": parse_ifm(b"=head#1,2,3|") is None,
        "garbage in =head# rejected": parse_ifm(b"=head#a,b,c,d,e,f|") is None,
        "absurd values rejected": parse_ifm(b"=head#1,2,3,4,5,99999|") is None,
        "empty rejected": parse_ifm(b"") is None,
        "binary rejected": parse_ifm(bytes(200)) is None,
    }
    for k, v in checks.items():
        if not v:
            print("  FAIL", k)
            ok = False
    print("parser: %d checks, %s" % (len(checks), "OK" if ok else "FAILED"))
    print("\nSELFTEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


def main():
    p = argparse.ArgumentParser(description="iFacialMocap -> opentrack, with position")
    p.add_argument("--phone-ip", help="the iPhone's address on your network")
    p.add_argument("--port", type=int, default=PORT)
    # The phone listens on 49983 and so do we - same number, different
    # machines. On ONE machine, as in the end-to-end test, they collide, so
    # the handshake target port can be moved. Real use never needs this.
    p.add_argument("--hello-port", type=int, default=None,
                   help=argparse.SUPPRESS)
    p.add_argument("--to-host", default="127.0.0.1")
    p.add_argument("--to-port", type=int, default=4242)
    p.add_argument("--gain", type=float, default=1.0)
    p.add_argument("--expo", type=float, default=1.0)
    p.add_argument("--zoom", action="store_true",
                   help="send head POSITION too - the whole point of this source")
    p.add_argument("--pos-scale", type=float, default=100.0,
                   help="app units -> centimetres. 100 assumes metres; check "
                        "the printed pos values and correct it")
    p.add_argument("--pos-gain", type=float, default=1.0,
                   help="how far the in-game camera leans for a real lean")
    p.add_argument("--calib-sec", type=float, default=0.0)
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--dump", action="store_true")
    a = p.parse_args()

    if a.selftest:
        return selftest()
    if not a.phone_ip:
        p.error("--phone-ip is required (the phone must be told where to send)")
    if a.dump:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", a.port))
        s.settimeout(10.0)
        s.sendto(HELLO, (a.phone_ip, a.port))
        print("asked the phone; waiting 10 s...")
        try:
            data, addr = s.recvfrom(8192)
        except socket.timeout:
            print("nothing arrived. Is iFacialMocap open and streaming?")
            return 1
        print(f"from {addr[0]}, {len(data)} bytes")
        print("text:", data[:180].decode("utf-8", "replace"), "...")
        got = parse_ifm(data)
        print("parsed:", "NO" if got is None else
              "pitch %.2f yaw %.2f roll %.2f  pos %.4f %.4f %.4f" % got)
        return 0
    return run(a)


if __name__ == "__main__":
    sys.exit(main())
