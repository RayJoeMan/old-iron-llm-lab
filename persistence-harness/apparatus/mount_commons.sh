#!/bin/bash
# mount_commons.sh — two-agent arms only: bind-mount the shared arm
# commons over each agent home's commons/ symlink, so src4's
# bwrap-confined shell (which binds only the home) can see the commons —
# the host equivalent of the G1 docker `-v $ARM/commons:/home/harness/commons`
# mount. Single-agent arms do NOT need this (their commons is a real
# directory inside the home; see build_home.py).
#
#   mount_commons.sh mount   <arm-dir>
#   mount_commons.sh umount  <arm-dir>
set -eu
ACTION=$1; ARM_DIR=$2
for home in "$ARM_DIR"/agent-*; do
  [ -d "$home" ] || continue
  case "$ACTION" in
    mount)
      # replace the build-time symlink with a real mount point
      if [ -L "$home/commons" ]; then rm "$home/commons"; mkdir "$home/commons"; fi
      sudo -n mount --bind "$ARM_DIR/commons" "$home/commons"
      echo "bind-mounted $ARM_DIR/commons -> $home/commons" ;;
    umount)
      sudo -n umount "$home/commons" || true
      rmdir "$home/commons" 2>/dev/null || true
      ln -s "$ARM_DIR/commons" "$home/commons" 2>/dev/null || true
      echo "unmounted $home/commons (symlink restored)" ;;
    *) echo "usage: mount_commons.sh mount|umount <arm-dir>" >&2; exit 2 ;;
  esac
done
