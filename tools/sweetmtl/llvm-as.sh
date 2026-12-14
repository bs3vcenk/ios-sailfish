#!/bin/sh
# llvm-as for the fixtures without an LLVM install: the Mac's own clang (Apple clang 21) assembles LLVM text to
# bitcode. It wraps the bitcode as a metallib's modules are wrapped (0x0B17C0DE), which the translator reads.
#   llvm-as.sh -o OUT.air IN.ll
[ "$1" = -o ] && [ $# = 3 ] || { echo "usage: llvm-as.sh -o OUT IN.ll" >&2; exit 2; }
exec env -u DEVELOPER_DIR -u IPHONEOS_DEPLOYMENT_TARGET /usr/bin/clang -x ir -emit-llvm -c -Wno-override-module -o "$2" "$3"
