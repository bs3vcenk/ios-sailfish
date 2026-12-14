#!/bin/sh
# Put a build (tools/sweetmtl/build-ios.sh) on the phone over SSH (README "SSH and Sileo"; USB link 192.168.7.2):
#   tools/sweetmtl/push.sh [clients-file]
# - /System/Library/Extensions/SweetMetal.bundle, the Metal plug-in the kernel names with boot-arg sweetmtl=1
#   (xnu 0223). The executable is written beside the old one and renamed, so processes that have it mapped keep
#   their copy; they take the new one when they start again.
# - /private/var/sweetmtl/clients (default test/mtltest.clients): the processes that get a Metal device.
# - the test tools in /var/root/mtl.
# - /private/var/sweetmtl/log: a client without a stderr of its own writes LOGDIR/<process>.log there.
# PHONE=root@host picks another address (the phone's Wi-Fi one).
set -e
H=$(cd "$(dirname "$0")" && pwd)
O=${OUT:-$H/out/ios}
P=${PHONE:-root@192.168.7.2}
C=${1:-$H/test/mtltest.clients}
B=/System/Library/Extensions/SweetMetal.bundle
ssh "$P" "mkdir -p $B/_CodeSignature /private/var/sweetmtl/cache /private/var/sweetmtl/log /var/root/mtl && chmod 777 /private/var/sweetmtl/cache /private/var/sweetmtl/log"
scp -q "$O/SweetMetal.bundle/SweetMetal" "$P:$B/SweetMetal.new"
scp -q "$O/SweetMetal.bundle/Info.plist" "$P:$B/Info.plist"
scp -q "$O/SweetMetal.bundle/_CodeSignature/CodeResources" "$P:$B/_CodeSignature/CodeResources"
scp -q "$C" "$P:/private/var/sweetmtl/clients.new"
scp -q "$O/mtltest" "$O/mtlbridgetest" "$O/mtlabitest" "$P:/var/root/mtl/"
ssh "$P" "mv $B/SweetMetal.new $B/SweetMetal && mv /private/var/sweetmtl/clients.new /private/var/sweetmtl/clients && ls -la $B/SweetMetal && grep -v '^#' /private/var/sweetmtl/clients | tr '\n' ' '"
echo
shasum -a 256 "$O/SweetMetal.bundle/SweetMetal" | cut -c1-16
