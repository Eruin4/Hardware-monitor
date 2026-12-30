#!/bin/bash
set -Eeuo pipefail
# shellcheck source-path=SCRIPTDIR source=kiosk-common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/kiosk-common.sh"

exec 9>"$kiosk_dir/launch.lock"
flock -x 9
stop_dashboard
launch_dashboard
tail -n 2 "$log"
echo "done"
