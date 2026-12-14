#!/bin/sh
# tools/jb/oslog.sh OUT.logarchive [N] [HOST]: the phone's unified log (os_log) over SSH, as an
# archive that "log show --archive" and Console read on a Mac. Copies the N newest Persist files
# (default 2), the Special and timesync files and the format strings (uuidtext). What logd still
# holds in memory is not in it: the newest few seconds can be missing.
#   log show --archive OUT.logarchive --info --debug --style compact --predicate 'process == "Sileo"'
set -e
A=${1:?usage: oslog.sh OUT.logarchive [N] [HOST]}
N=${2:-2}
HOST=${3:-root@192.168.7.2}
S="ssh -o ConnectTimeout=10 $HOST"
B=/var/jb/usr/bin
rm -rf "$A"
mkdir -p "$A"
$S "cd /var/db/diagnostics && $B/tar -cf - \$($B/ls -t Persist/*.tracev3 | $B/head -n $N) Special timesync version.plist" | tar -xf - -C "$A"
$S "cd /var/db/uuidtext && $B/tar -cf - ." | tar -xf - -C "$A"
# Info.plist from the timesync files (the boots the archive covers), as tools/mklogarchive.py does
python3 -I - "$(dirname "$0")/../mklogarchive.py" "$A" <<'PY'
import glob, importlib.util, os, plistlib, sys, uuid
spec = importlib.util.spec_from_file_location('mk', sys.argv[1])
mk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mk)
out = sys.argv[2]
b = mk.boots(glob.glob(os.path.join(out, 'timesync/*.timesync')))
old = {'OldestTimeRef': {'ContinuousTime': 0, 'UUID': b[0], 'WallTime': 0}}
plistlib.dump({
    'OSArchiveVersion': 4,
    'ArchiveIdentifier': str(uuid.uuid4()).upper(),
    'SourceIdentifier': str(uuid.uuid4()).upper(),
    'EndTimeRef': {'ContinuousTime': 10 ** 16, 'UUID': b[-1], 'WallTime': 10 ** 18},
    **{k + 'Metadata': old for k in ('Persist', 'Special', 'Signpost', 'HighVolume', 'Live')},
}, open(os.path.join(out, 'Info.plist'), 'wb'))
PY
echo "$A: $(ls "$A/Persist" | wc -l | tr -d ' ') Persist files, $(du -sh "$A" | cut -f1)"
