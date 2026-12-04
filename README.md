# RTK native hardware monitor

## 2026-11-08 miniPC display deployment

The operational display now runs on miniserver (192.168.0.5), using Xorg/Openbox and the native C/GTK app.
The main server kiosk watchdog is disabled. The miniPC feed retains PC/server telemetry and adds service health at the footer.
See [minipc-ops/README.md](../minipc-ops/README.md) for current collection, display policy and operation details.


A C / GTK 3 / Cairo telemetry display for the dedicated 1200×1920 monitor.

The display uses a monochrome canvas and two identical 610-point host cards.
Both cards share the same renderer, spacing, headings, type scale and order:

- Compact machine name and connection state.
- CPU utilization, memory utilization and CPU temperature, each with a large
  number and history trace.
- GPU utilization, temperature and power in the same positions on both hosts.
- VRAM capacity, GPU model and power limit when supplied by the collector.
- Memory capacity and usage bar, followed by download and upload rates with
  separate history traces. Agent version or uptime sits under VRAM capacity.
  Network rates use decimal Mbps/Kbps, converted from feed bytes/second (×8).

Room temperature and humidity live in a separate environment strip. The bottom
panel contains three server filesystems, one NVMe composite temperature, and a
compact miniPC panel showing CPU load/package temperature, RAM, system disk,
network rates and uptime. Per-core, ACPI and duplicate NVMe sub-sensors are not
displayed. PC and server headings both show the actual report age. GPU model
names and configured power limits are omitted; measured GPU watts remain.
Missing readings use an em dash, and the last valid SSD temperature is retained
when a partial source poll omits it.

## Build

On Ubuntu, install the compiler and development libraries:

```sh
sudo apt-get install -y build-essential pkg-config libgtk-3-dev libsoup-3.0-dev libjson-glib-dev
cd ~/project/minipc/rtk-hardware-monitor  # on eruinserver
# cd ~/project/rtk-hardware-monitor      # on miniserver
make
make check
make preview
```

`preview-native.png` uses sample data and is rendered by the actual C renderer.
The checks and preview generation work without a graphical display. Pango
handles Unicode, Korean text, and ellipsis; install `fonts-noto-cjk` if needed.

`make check` runs a syntax-only C compilation, shell checks, launcher regression
checks, and the headless C self-test. `make check-syntax` only needs the compiler
and development headers; `make check-shell` needs Bash and Python 3, with no GTK
or display. Launcher tests mock process and desktop commands and make no network
requests.

Run in a graphical session:

```sh
./hardware-dashboard
```

## Runtime

- Asynchronous HTTP fetch from `http://127.0.0.1:8088/status.json` every 3 seconds.
- Only one request at a time, a 2-second socket timeout, a 5-second total request
  deadline, and a 2 MiB response cap. Timed-out requests retain the last snapshot
  and the next refresh can retry.
- Repaints when the JSON or connection state changes, or GTK requests a redraw.
- Keeps the last valid snapshot on HTTP, transport, or JSON errors.
- Displays up to 90 history samples, three filesystems, and twelve temperature
  sensors. No browser, animation loop, Python runtime, or image assets.
- Preserves the title `Eruin Hardware Dashboard` and WM class
  `eruin-hardware-dashboard` / `EruinHardwareDashboard` for monitor placement.
- Uses a borderless maximized window instead of the fullscreen hint, retaining
  the existing workaround for Mutter direct-scanout transitions.
- Supports SIGINT/SIGTERM with cancellation and draining of pending requests.

## Legacy desktop launchers

The native launchers are `scripts/restart-kiosk.sh` and
`scripts/kiosk-watchdog.sh`. They find the binary beside the `scripts/` directory
and match its literal command line for the current user. The watchdog uses
`curl` to probe the local feed and only launches when it is healthy. It retries
failed launches and restarts after recovery from two or more failed probes.

Run the launchers as the desktop user. They use the current `XDG_RUNTIME_DIR`
(default `/run/user/$(id -u)`) and preserve supplied display/session variables,
or detect `wayland-0` / `wayland-1`. The runtime directory must be owned by the
user with no group/other access. Logs and lock files live in its private
`rtk-hardware-monitor/` subdirectory, rather than `/tmp`; each launch replaces
`hardware-dashboard.log`. `flock` (util-linux) prevents duplicate watchdogs and
serializes manual restarts with watchdog actions. A restart returns failure if
the executable is missing, the old process does not stop, or the new one exits.
On the main server, the former `eruin-kiosk-watchdog.service` is disabled.
The miniPC display runs under `minipc-kiosk.service`.

The retired Firefox placement and original-account input/font setup scripts
have been removed. The native launchers above remain available for deployment.
Earlier Python/WebKit implementations and backups mentioned in older
documentation are not included in this source tree.
CPU and power savings have not been benchmarked.

## Code antislop check

Run `python3 scripts/antislop.py .` (or `make check-antislop`) for offline C and
shell checks. Use `python3 scripts/antislop.py . --json` for JSON findings and
`python3 tests/test_antislop.py` (or `make test-antislop`) for offline fixtures.
Both targets are included in `make check`. Python 3 uses only its standard library.

Rules, severities, file exclusions and license recognition live in
`scripts/antislop-rules.json`; `--config PATH` selects another configuration.
Diagnostics use `file:line:rule:message`; JSON also includes severity and secret
kind. Secret diagnostics never include matched values. Stub bodies and potential
credentials are errors; other rules are warnings. Exit status is 1 for any error,
0 for warnings only or no findings, and 2 for invalid input/configuration.

For an intentional pattern, add `antislop: ignore` with a reason in a comment on
the same line, or immediately above it. Generated C files, vendor directories,
license comments and deliberately failing fixtures are excluded by config.
These conservative lexical checks need review: they cannot prove arbitrary C or
shell control flow, infer intent, or find every kind of credential.
