# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

case ${HERCULES_LANE-} in
    '') lane_prefix=hercules lane_images=hercules lane_cache=hercules-check
        lane_baseline_ports=(8088 8443) lane_compat_ports=(8488 8843) ;;
    go) lane_prefix=hgo lane_images=hercules-go lane_cache=hercules-go-check
        lane_baseline_ports=(9508 9543) lane_compat_ports=(9548 9553) ;;
    *) printf 'error: unsupported HERCULES_LANE %s\n' "$HERCULES_LANE" >&2
       exit 2 ;;
esac
lane_cache=${XDG_CACHE_HOME:-$HOME/.cache}/$lane_cache
