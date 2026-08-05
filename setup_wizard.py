"""Guided setup. Placement first, because nothing downstream can rescue it.

Written after watching one experienced operator break their own working rig
twice by moving the phone. Measured, both times: phone in front of the face,
7 degrees of wander at rest; phone off to one side, 31 to 74 degrees. The
symptom is identical either way - "the camera looks somewhere wrong" - and the
instinct is to re-centre, which cannot possibly help, because calibration
removes a CONSTANT offset and this is not one.

So the order here is not negotiable:

    1. is the phone talking to us at all
    2. is it placed where the face can be read      <- refuses to continue
    3. only now, learn the resting pose
    4. clear opentrack's own zero as well
    5. check each axis actually goes the right way

Step 2 exists to say "move the phone" instead of letting someone spend an
evening tuning numbers that cannot fix geometry.
"""
import json
import math
import mmap
import os
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import noir  # noqa: E402 - for read_status; one definition of "phone is live"

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "setup_result.json")


def shm():
    try:
        return mmap.mmap(-1, 4096, "FT_SharedMem", access=mmap.ACCESS_READ)
    except OSError:
        return None


def read(m):
    m.seek(0)
    b = m.read(64)
    did = struct.unpack_from("<I", b, 0)[0]
    y, p, r = struct.unpack_from("<3f", b, 12)
    return did, y * 57.2957795, p * 57.2957795, r * 57.2957795


def sample(m, secs):
    ids, ys, ps, rs = set(), [], [], []
    t0 = time.time()
    while time.time() - t0 < secs:
        d, y, p, r = read(m)
        ids.add(d); ys.append(y); ps.append(p); rs.append(r)
        time.sleep(0.02)
    return ids, ys, ps, rs


def say(*a):
    print(*a, flush=True)


class Aborted(Exception):
    """No one is answering - stop, do not spin."""


def ask(prompt):
    """EOF means ABORT, not 'the user pressed Enter'.

    Returning "" on EOF read as a plain Enter, so every retry loop that offers
    "press Enter to measure again" became infinite the moment stdin was closed -
    running SETUP.bat with no console re-ran step 2 forever. A prompt nobody can
    answer is a reason to stop.
    """
    try:
        return input("  " + prompt).strip().lower()
    except EOFError:
        raise Aborted("stdin closed")


def frozen(ys, ps, rs):
    """Has the pose not changed AT ALL - the signature of a stopped phone.

    Bit-identical floats across hundreds of samples do not happen on a live
    ARKit feed; even a statue jitters in the third decimal. What does produce
    them is opentrack replaying its last pose after the phone went quiet.
    """
    return len(set(zip(ys, ps, rs))) <= 2


def step1_alive(m):
    """Ask the tracker, not opentrack.

    This step used to read FT_SharedMem and pass if DataID was moving. It
    always is: opentrack ticks its own pipeline with or without input, and
    keeps serving the last pose forever once the phone stops. Verified with the
    phone actually stopped - 148 distinct DataIDs in three seconds, ONE distinct
    pose, and this step reported "yes - data is flowing". The next step then
    measured zero wander and called that placement GOOD.
    """
    say("\n[1/5] Is the phone sending?")
    state, s = noir.read_status()
    if state == "no-tracker":
        say("  NO - the tracker is not running.")
        say("      Start it first: double-click \"Head tracking - start\".")
        return False
    if state == "stale":
        say(f"  NO - the tracker is running, but the phone stopped "
            f"{s.get('age_s', '?')}s ago.")
        say(f"      It did receive {s.get('frames', 0)} frames, so the setup is")
        say("      right and the stream dropped. Usually one of:")
        say("      * the phone screen locked, or Live Link Face went to the")
        say("        background - it must stay open and awake, on charge")
        say("      * the phone left the Wi-Fi")
        return False

    # The tracker is receiving. Now check the far end really carries it, since
    # a live phone and a dead relay look the same from the driver's seat.
    ids, ys, ps, rs = sample(m, 2.0)
    if len(ids) < 5:
        say("  the phone is sending, but opentrack is not running its pipeline.")
        say("      Press Start in opentrack.")
        return False
    if frozen(ys, ps, rs):
        say("  the phone is sending and opentrack is stuck on one pose.")
        say("      Press Stop then Start in opentrack.")
        return False
    say(f"  yes - {s.get('rate', 0)} frames/s from the phone, and opentrack "
        f"is passing them on.")
    return True


def step2_placement(m):
    """The gate. Wander at rest cannot be calibrated away.

    A noise floor read as a quality score has one catastrophic failure mode: no
    signal at all scores PERFECT. This step once handed a stopped phone
    "GOOD (0 deg). This placement works." Silence is checked for first, before
    quietness is treated as a virtue.
    """
    while True:
        say("\n[2/5] Is the phone placed well?")
        say("      Sit the way you drive. Look at the middle of the screen.")
        ask("Press Enter, then HOLD STILL for ten seconds... ")
        # Settle first. Pressing Enter means reaching for the keyboard, and
        # measuring from that instant writes the hand coming back into a
        # "wander at rest" figure - a systematic error, always upward, in the
        # one number this whole step turns on.
        say("  settling...")
        time.sleep(3.0)
        say("  measuring...")
        ids, ys, ps, rs = sample(m, 10.0)

        state, s = noir.read_status()
        if state != "live" or frozen(ys, ps, rs):
            say("  the stream died during the measurement - nothing to judge.")
            say("      (a stopped phone measures as perfectly steady, which is")
            say("       why this is checked rather than scored)")
            if ask("Phone awake again? Enter to retry, or 'skip': ") == "skip":
                return 999.0
            continue

        spans = {"left/right": max(ys) - min(ys),
                 "up/down": max(ps) - min(ps),
                 "tilt": max(rs) - min(rs)}
        worst = max(spans.values())
        for k, v in spans.items():
            say(f"      {k:<11} drifts {v:5.1f} deg while you sit still")

        if worst <= 5:
            say(f"  GOOD ({worst:.0f} deg). This placement works.")
            return worst
        if worst <= 12:
            say(f"  USABLE but noisy ({worst:.0f} deg).")
            if ask("Continue anyway? [y/N] ").startswith("y"):
                return worst
            continue

        say(f"  TOO NOISY ({worst:.0f} deg). Calibration CANNOT fix this -")
        say("  it removes a fixed offset, and this is a moving one.")
        say("")
        say("  Put the phone IN FRONT of you, not to the side:")
        say("      * centred on the screen, just below or above it")
        say("      * lens pointed at your face, about an arm's length")
        say("      * light on your face, not behind you")
        say("")
        say("  Measured on this very rig: in front 7 deg, off to one side 31-74.")
        if ask("Moved it? Press Enter to measure again, or 'skip' to ignore: ") == "skip":
            return worst


def step3_centre(gain_args):
    say("\n[3/5] Learning your resting pose.")
    say("      Sit as you drive, look at the middle of the screen.")
    ask("Press Enter, then hold still for five seconds... ")
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine "
                    "-like '*noir.py*' -and $_.Name -like 'python*' } | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                   capture_output=True)
    time.sleep(2)
    log = os.path.join(HERE, "live.log")
    # --save: the wizard's profile has to outlive this window, or the next
    # double-click on "start" or "re-centre" silently reverts to gain 1.
    cmd = ("Start-Process -FilePath 'py' -ArgumentList "
           "'-u','noir.py','--save','--calib-sec','4','--stats-sec','60'," + gain_args +
           f" -RedirectStandardOutput '{log}' -RedirectStandardError "
           f"'{os.path.join(HERE, 'live.err')}' -WindowStyle Hidden")
    subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                   cwd=HERE, capture_output=True)
    time.sleep(10)
    got = None
    if os.path.exists(log):
        for line in open(log, encoding="utf-8", errors="replace"):
            if line.startswith("neutral pose:"):
                got = line.strip()
    if got:
        say("  " + got)
        return True
    say("  the phone stopped sending during calibration - try again")
    return False


def step4_opentrack():
    say("\n[4/5] Clearing opentrack's own centre.")
    say("      (it adopts whatever pose it sees when tracking starts, and")
    say("       that may have been captured while things were wrong)")
    out = subprocess.run(["powershell", "-NoProfile", "-File",
                          os.path.join(HERE, "tools", "recenter_opentrack.ps1")],
                         capture_output=True, text=True).stdout.strip()
    say("  " + (out or "opentrack not running - skipped"))


def step5_axes(m):
    say("\n[5/5] Do the axes go the right way?")
    say("      Look at the game. One axis at a time.")
    flips = []
    for label, idx, expect in (("turn your head RIGHT", 1, "the view should go RIGHT"),
                               ("look DOWN", 2, "the view should go DOWN"),
                               ("tilt your head to the RIGHT shoulder", 3,
                                "the horizon should tilt the same way")):
        say(f"\n  {label} - {expect}")
        a = ask("Did it? [y/n/skip] ")
        if a.startswith("n"):
            flips.append(("yaw", "pitch", "roll")[idx - 1])
    if flips:
        say("\n  Wrong way round: " + ", ".join(flips))
        say("  Add these when starting the tracker: " +
            " ".join("--flip-" + f for f in flips))
    else:
        say("\n  All three correct.")
    return flips


# The tuning the wizard starts from.
#
# 1:1 and linear, deliberately. This used to read gain 4, expo 1.5, pitch-gain
# 5, deadzone 1.5 - a profile that had been invented, never confirmed in a game,
# and then written in here as the default. Driven, it was "way too much, and it
# should be smooth": gain 4 with expo 1.5 amplifies non-linearly, and a deadzone
# makes the camera sit dead still and then jump, which is the opposite of
# smooth. Plain 1:1 is the setting the operator actually called a win.
#
# Sensitivity is a preference, not a fact, so it belongs behind SENSITIVITY.bat
# where someone chooses it and sees the result - not baked in here as if it
# were measured.
BASE_PROFILE = "'--gain','1','--expo','1'"


def main():
    try:
        return _main()
    except Aborted:
        say("\n  stopped - this needs a real console to answer its questions.")
        say("  Double-click \"Head tracking - SETUP\" on the Desktop.")
        return 1
    except KeyboardInterrupt:
        say("\n  cancelled.")
        return 1


def _main():
    gain_args = BASE_PROFILE
    say("=" * 62)
    say("  HEAD TRACKING - SETUP")
    say("=" * 62)

    m = shm()
    if m is None:
        say("\n  opentrack is not running. Start it, press Start, then run this again.")
        return 1
    if not step1_alive(m):
        return 1
    wander = step2_placement(m)
    if not step3_centre(gain_args):
        return 1
    step4_opentrack()

    m2 = shm()
    ids, ys, ps, rs = sample(m2, 4.0)
    off = max(abs(sum(v) / len(v)) for v in (ys, ps, rs))
    say(f"\n  resting centre is now {off:.0f} deg off "
        f"({'good' if off < 10 else 'still off - re-run this'})")

    flips = step5_axes(m2)
    json.dump({"wander_deg": wander, "centre_off_deg": off, "flips": flips},
              open(STATE, "w"))
    say("\n" + "=" * 62)
    say("  Done. Go and drive.")
    say("  Moved the phone? Run this again - placement is the thing that")
    say("  breaks first and it cannot be fixed further down the chain.")
    say("=" * 62)
    return 0


if __name__ == "__main__":
    sys.exit(main())
