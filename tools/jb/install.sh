#!/bin/sh
# tools/jb/install.sh OUT [HOST]: second stage, from the computer. The phone runs the first
# stage's sshd (see tools/jb/stage.py); HOST defaults to the USB link, root@192.168.7.2.
# Sends the bootstrap tar and unpacks it on the phone with the phone's own tar (owners, modes
# and links as Procursus made them), then the packages and setup.sh, and runs setup.sh.
set -e
OUT=${1:?usage: install.sh OUT [HOST]}
HOST=${2:-root@192.168.7.2}
P=$OUT/push
[ -f "$P/bootstrap.tar" ] || { echo "no $P/bootstrap.tar: run tools/jb/stage.py $OUT first" >&2; exit 1; }
S="ssh -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 $HOST"
B=/var/jb/usr/bin

$S "$B/uname -a"
if $S "[ -f /var/jb/Library/dpkg/status ]"; then
	# a second unpacking would put dpkg's database back to the bootstrap's
	echo "install.sh: the bootstrap is there already"
else
	echo "install.sh: the bootstrap ($(du -h "$P/bootstrap.tar" | cut -f1))"
	# only ./var/jb of the archive, so /private/var itself keeps its owner and mode; tar unlinks a
	# file before it writes one of that name, which is what lets it replace the running first stage
	$S "$B/tar -xpf - -C /private ./var/jb" < "$P/bootstrap.tar"
fi
echo "install.sh: packages and setup.sh"
COPYFILE_DISABLE=1 tar -cf - -C "$P" debs setup.sh rc.sailfish authorized_keys |
	$S "$B/mkdir -p /var/jb/var/root/sailfish-setup && $B/tar -xof - -C /var/jb/var/root/sailfish-setup"
$S "$B/sh /var/jb/var/root/sailfish-setup/setup.sh"
