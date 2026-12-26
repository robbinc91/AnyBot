#!/bin/sh
# AnyBot workspaces-init: prepare the shared workspaces volume (runs once as root, then exits).
#
# The backend (uid 10001, gid 10001) stages files in /data/workspaces/<user_id>; sandbox
# containers (uid 10002, gid 10001) mount that directory at /workspace. Both share GID 10001
# (`anybot`). The volume root and every per-user directory are group-owned by 10001 with mode
# 2770 (setgid), and nothing is world-accessible (architecture §14.1).
#
# Plain Unix modes are not enough on their own: with the default umask 022, a directory the
# backend creates with mkdir() ends up 2755 and files 0644, so the sandbox could not write.
# A default POSIX ACL "group::rwx" on every directory makes newly created directories 2770
# and files 0660 (group read/write) regardless of the creating process's umask, so neither
# the backend nor commands inside the sandbox need to change their umask.
set -eu

WS=/data/workspaces
SHARED_GID=10001

chown "10001:$SHARED_GID" "$WS"

# Existing content (e.g. upgrades from Milestone 1): share the group and group read/write.
chgrp -R "$SHARED_GID" "$WS"
find "$WS" -type d -exec chmod 2770 {} +
find "$WS" -type f -exec chmod g+rw,o-rwx {} +
chmod 2770 "$WS"

# Drop stale ACL entries, then access + default ACL: group anybot keeps rwx on
# existing and future directories.
find "$WS" -exec setfacl -b -k {} +
find "$WS" -type d -exec setfacl -m g::rwx -d -m u::rwx,g::rwx,o::--- {} +

echo "workspaces-init: $WS ready (owner 10001, shared gid $SHARED_GID, mode 2770, default ACL group::rwx)"
