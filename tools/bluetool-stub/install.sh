#!/bin/zsh
# Overwrite /usr/sbin/BlueTool on the phone (TWRP, adb) with out/BlueTool, in place: only the
# file's own blocks on userdata, after checking they hold the IPSW's BlueTool (ORIG); the stub
# is zero-padded to the original size, so the catalog entry stays valid. Read back after.
# Usage: install.sh ORIG_BLUETOOL        (e.g. the mounted root image's usr/sbin/BlueTool)
#        install.sh --restore ORIG        (write the original back)
set -eu
H=${0:A:h}
R=$H/../..
DEV=/dev/block/sda35
restore=0
[[ ${1:-} == --restore ]] && { restore=1; shift; }
ORIG=$1
T=$(mktemp -d)
ext=("${(@f)$(python3 -I $R/research/tools/hfsread.py $DEV /usr/sbin/BlueTool --extents)}")
read bs size <<< "$ext[1]"
(( size == $(stat -f %z $ORIG) )) || { print "size on the phone $size != original $(stat -f %z $ORIG)"; exit 1; }
print "BlueTool: $size bytes, block size $bs, extents: ${ext[2,-1]}"
# what is there now
: > $T/now
for e in $ext[2,-1]; do
	read st cnt <<< "$e"
	adb shell "dd if=$DEV of=/tmp/bt.part bs=$bs skip=$st count=$cnt 2>/dev/null" && adb pull -q /tmp/bt.part $T/part && cat $T/part >> $T/now
done
truncate -s $size $T/now
if (( restore )); then
	cp $ORIG $T/new
else
	cmp -s $T/now $ORIG || { cmp -s <(head -c $(stat -f %z $H/out/BlueTool) $T/now) $H/out/BlueTool && print "the stub is already installed" && exit 0; print "the blocks do not hold the original BlueTool: refusing"; exit 1; }
	cp $H/out/BlueTool $T/new
	truncate -s $size $T/new
fi
# write extent by extent
off=0
for e in $ext[2,-1]; do
	read st cnt <<< "$e"
	dd if=$T/new of=$T/chunk bs=$bs skip=$off count=$cnt 2>/dev/null
	adb push -q $T/chunk /tmp/bt.chunk >/dev/null
	adb shell "dd if=/tmp/bt.chunk of=$DEV bs=$bs seek=$st count=$cnt 2>/dev/null && sync"
	off=$(( off + cnt ))
done
adb shell 'echo 3 > /proc/sys/vm/drop_caches; rm -f /tmp/bt.chunk /tmp/bt.part'
: > $T/back
for e in $ext[2,-1]; do
	read st cnt <<< "$e"
	adb shell "dd if=$DEV of=/tmp/bt.part bs=$bs skip=$st count=$cnt 2>/dev/null" && adb pull -q /tmp/bt.part $T/part && cat $T/part >> $T/back
done
truncate -s $size $T/back
cmp $T/back $T/new && print "VERIFY OK: $(shasum -a 256 $T/new | cut -c1-16)"
rm -rf $T
