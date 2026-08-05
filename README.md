# noir-head-tracker

**Head tracking for games from an iPhone. No infrared camera, no clip on your
headset, no app to build yourself, nothing to buy.**

*"NoIR" — as in no IR. That is the whole pitch: the infrared hardware is the
part you don't need.*

Turn your head, the camera in the game turns with you — American Truck
Simulator, ETS2, DCS, MSFS, anything that speaks TrackIR or FreeTrack.

> ### ⚠️ Status: not yet validated on live hardware
> The wire format is proven by tests (see below). What has **not** happened yet
> is a person sitting in front of a real phone with a real game running. Until
> that is done and the numbers are published here, treat this as unfinished.

---

## Why this exists

An IR head tracker costs $130–170. The sensor to replace it is already on your
desk: every iPhone with Face ID has a TrueDepth camera that tracks your head 60
times a second, and Epic gives away the app that streams it — **Live Link Face**,
free on the App Store.

That stream is used by animators for facial capture. Past the 52 face shapes it
also carries three numbers nobody in the simulator world seems to have picked
up: head yaw, pitch and roll. NoIR reads them and hands them to
[opentrack](https://github.com/opentrack/opentrack), which every TrackIR-aware
game already knows how to listen to.

**~200 lines of Python between a free app and a free relay.**

## Two sources: 3DOF free, 6DOF if you want to lean

| | `noir.py` — Live Link Face | `ifm.py` — iFacialMocap |
|---|---|---|
| phone app | **free** (Epic, App Store) | paid, about $8 |
| turn / tilt your head | yes | yes |
| **lean in, peek around** | **no** | **yes** |

**Live Link Face carries no head position, and that is not fixable in code.**
Its packet is exactly 61 floats — 52 blend shapes, three head angles, six eye
angles — and a capture from a real phone is 312 bytes, which is the header plus
those 61 and *not one byte more*. There is nowhere for position to hide.

ARKit itself knows where your head is; Epic's app simply does not send it.
[iFacialMocap](https://www.ifacialmocap.com/) does, in a documented text
protocol, so `ifm.py` speaks that instead and gives you the lean.

Before buying anything, try
[HeadLink](https://apps.apple.com/app/id6749456065) — 6DOF straight into
opentrack with a free 48-hour trial. If it suits you, none of this is needed.

Windows only. Needs an iPhone/iPad with Face ID (iPhone X or newer).

## Setup

1. **opentrack** — install it, then set
   Input = `UDP over network` (port 4242), Output = `freetrack 2.0 Enhanced`,
   and **Filter = `Hamilton`**.

   > The filter is not a detail, and the size of the head movement changes the
   > answer by two orders of magnitude. Measured into the freetrack shared
   > memory the game reads, medians of nine trials:
   >
   > | | 40° snap | 3° correction |
   > |---|---|---|
   > | `Hamilton` | **2.2 ms** | **2.0 ms** |
   > | `Accela` (opentrack's default) | 63.5 ms | **368 ms** |
   >
   > `Accela` is nonlinear on purpose: it passes big movements and crushes small
   > ones to kill jitter. Benchmark it with a 40° snap and it looks like a 60 ms
   > tax. Use it the way a driver actually uses head tracking — small, constant
   > corrections — and it is **a third of a second behind you**. The single
   > large-step number in the first version of this table hid that completely.
   >
   > `EWMA` (12.8 ms at 40°) is the fallback if `Hamilton` feels jittery.
2. **Live Link Face** on the phone — Settings → Live Link → Add Target → your
   PC's IP. Keep Capture Mode on **ARKit** (MetaHuman Animator streams
   something else entirely).
3. **NoIR**:
   ```
   py noir.py --calib-sec 3
   ```
   Sit straight for those three seconds — it learns your resting pose, so the
   game camera does not sit permanently off-centre.
4. Press **Start** in opentrack. The octopus should follow your head.
5. Launch the game. In ETS2/ATS, head tracking is on by default once opentrack
   is running.

**Put the phone IN FRONT of you** — under or over the monitor, lens on your
face. Not off to one side. Measured on a real rig: moved from beside the
monitor to in front of it, the reading at rest went from **74° of wander to
7°**. Calibration removes a constant offset; it cannot remove wander, and from
the driver's seat the two look identical.

**If an axis still runs backwards**, use `--flip-yaw`, `--flip-pitch` or
`--flip-roll`. The defaults are correct for the placement above — settled in a
truck cab, not derived — and this version of opentrack has no per-axis Invert
checkbox to fall back on.

**If nothing arrives**, run `py noir.py --dump`. Ninety percent of the time it
is Windows Firewall blocking Python, or the phone being on a different Wi-Fi
band (2.4 vs 5 GHz on the same router still counts as the same network, guest
networks do not).

## Tuning

| Flag | What it does |
|---|---|
| `--calib-sec 3` | learn your resting pose. Recommended, off by default |
| `--deg N` | degrees per raw unit (default 45) |
| `--limit N` | soft-limit the angles. Off by default, on purpose |
| `--stats-sec N` | print your measured range every N seconds |

Shape the *response curve* in opentrack, not here. NoIR deliberately sends
honest degrees — amplifying in two places at once is how you end up with a
camera that snaps and no idea which knob caused it.

`--stats-sec` prints the range your head actually covers. The scale of the raw
Live Link values is not documented anywhere reliable, so 45°/unit is an
estimate; measure yourself and set `--deg` to what you see.

## Tests

```
py noir.py --selftest   # packet layout, parser, garbage rejection
py test_noir.py         # end-to-end, with neither phone nor opentrack
```

`test_noir.py` runs the simulator into the tracker and decodes what comes out
the far end, asserting the angles *sweep* by the amount driven. A stream of
well-formed zeros passes a format check; it does not pass this.

## Prior art

- [opentrack PR #1423](https://github.com/opentrack/opentrack/pull/1423) adds
  Live Link as a native opentrack input. Open since February 2022, unmerged —
  using it means building opentrack yourself.
- [iOSHeadTrack](https://github.com/ce3c/iOSHeadTrack) — gyroscope based, so
  the phone is strapped to your head; needs a Mac and Xcode to build.
- [AITrack](https://github.com/AIRLegend/aitrack) — webcam and a neural net. No
  phone at all. If you do not own an iPhone, start there.
- Eyeware Beam and SmoothTrack do this well and are paid, closed-source apps.

NoIR's only claim is the cheapest path in: an app already in the App Store, a
relay already installed, and a script you do not have to compile.

## Notes on the wire format

The opentrack UDP input packet is 48 bytes — six `float64` in host byte order —
and the field order is **`x, y, z, yaw, pitch, roll`**. Translation first.

Most public documentation and forum posts state the opposite order, angles
first. That layout belongs to opentrack's UDP *output*. Ground truth is
[`tracker-udp/ftnoir_tracker_udp.cpp`](https://github.com/opentrack/opentrack/blob/master/tracker-udp/ftnoir_tracker_udp.cpp),
where the six doubles land in the pose array unchanged and rotation is read
from index 3. Get it backwards and nothing errors — opentrack's octopus simply
never moves. There is a self-test pinning this down.

## Licence

MIT. Live Link Face is Epic's app and is neither included nor modified here —
NoIR only receives the UDP it broadcasts. opentrack is a separate GPL program
that NoIR talks to over a socket, not a library it links against.
