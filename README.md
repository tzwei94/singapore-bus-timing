# Singapore Bus Timing

Native Tkinter display for two Singapore bus stops, sized for an 800×480 screen.

## Setup

Raspberry Pi OS Lite (32-bit) needs Python's Tkinter package and a running X11 session. A full desktop is optional. For a minimal X11 setup:

```bash
sudo apt update
sudo apt install python3-venv python3-tk xserver-xorg xinit openbox
```

From the Pi's local console, start a minimal session with `startx /usr/bin/openbox-session -- :0`. Arrange for that session to start at boot if using the systemd service; setting `DISPLAY=:0` alone does not start X11. See [service setup](README-SERVICE.md).

In the project directory, create and activate a virtual environment, then install the packages:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` with your LTA DataMall API key and the two bus stop codes. Keep the key private; do not commit `.env`.

```dotenv
# Get the API key from LTA DataMall.
API_KEY=your_lta_api_key
BUS_STOP_CODE_A=your_first_bus_stop_code
BUS_STOP_CODE_B=your_second_bus_stop_code
```

The large heading pairs **Downstairs** or **Opposite** with the stop name. The five-digit code appears in smaller text at the upper right, above the refresh status. The direction and code appear immediately while the app looks up the name. Rename the directions with `BUS_STOP_LABEL_A` and `BUS_STOP_LABEL_B`. For a custom name that also works offline, set `BUS_STOP_NAME_A` or `BUS_STOP_NAME_B` in `.env`. Leaving a name blank enables lookup for that stop. [LTA Bus Stops API](https://datamall.lta.gov.sg/content/dam/datamall/datasets/LTA_DataMall_API_User_Guide.pdf#page=25)

## Usage

Run in a working graphical session:

```bash
source .venv/bin/activate
python main.py
```

The app polls both stops on one background worker, leaving the clock and interface responsive during HTTP requests. It refreshes every 30 seconds and retries after errors. Each request has a 3.05-second connect timeout and a 10-second read timeout; these are not a total end-to-end deadline.

A failed stop retains its last successful arrivals with a visible retrying/stale status, while the other stop can still update. Countdowns are recalculated every second from arrival timestamps, and expired arrivals disappear even when offline. A successful response with no services shows an explicit empty state. Errors are logged to stderr, or the journal when run as a service.

Malformed arrival slots retain the previous estimate and mark the stop stale until a valid response arrives. Legitimately empty slots show `--`.

## Countdown colors

These are the defaults. To change them, copy the settings you want from [.env.example](.env.example) into `.env` and restart the app.

| Minutes shown | Background | Traveling alone | With your baby |
| --- | --- | --- | --- |
| 0–2 | Red | You might miss it. | Aim for the next bus. |
| 3–4 | Yellow | Leave now to catch it. | Aim for the next bus. |
| 5–7 | Sky blue | You have time. | Tight. Leave now if you're ready. |
| 8+ | White | Comfortable walk. | Comfortable walk. |

The bands are a guide based on the displayed estimate. Gray with `--` means there is no current arrival estimate.

Countdowns and their icons use near-black at 0–4 minutes. From 5 minutes onward they use navy for single-deckers, dark green for double-deckers, and near-black for other or unknown bus types.

`RED_MAX_MINUTES`, `YELLOW_MAX_MINUTES`, and `BLUE_MAX_MINUTES` are inclusive upper limits. Use increasing nonnegative whole numbers. White starts above the blue limit. For example, `BLUE_MAX_MINUTES=9` moves the start of white to 10 minutes.

The four `COUNTDOWN_*_BG` variables control the backgrounds. `COUNTDOWN_INK` controls text and icons in the first two bands and for unknown bus types. `SINGLE_DECK_INK` and `DOUBLE_DECK_INK` apply in the last two bands. Write colors as quoted six-digit hex values, for example `COUNTDOWN_RED_BG="#FF4C4C"`.

Use `COUNTDOWN_WHITE_BG` to customize the longest band. Older configurations using the previous default green switch to white automatically. A custom `COUNTDOWN_GREEN_BG` color still applies until you set `COUNTDOWN_WHITE_BG`.

## Arrival icons

Each populated arrival has a source icon: a clock for operator-schedule times (`Monitored=0`), a location pin for location-based predictions (`Monitored=1`), or `?` when the source is unknown. A two-level bus silhouette replaces `(DD)` for double-deckers. A compact legend appears below the board.

The stale/retrying status shows how fresh the estimates are. Empty or expired slots show no icons. The icons use native Canvas shapes, so no emoji font or new package is required.

## Tests

The data and refresh tests use Python's standard-library test runner:

```bash
python -m unittest discover -s tests -v
```
