#!/bin/sh
# Build the BlueTool stand-in for iOS 16 arm64 with the Xcode 15 SDK, ad-hoc signed -> out/BlueTool
set -e
H=$(cd "$(dirname "$0")" && pwd)
export DEVELOPER_DIR=$H/../../research/xcode15/Xcode.app/Contents/Developer
mkdir -p "$H/out"
xcrun -sdk iphoneos clang -arch arm64 -miphoneos-version-min=16.0 -O2 -Wall -o "$H/out/BlueTool" "$H/bluetool-stub.c"
xcrun codesign -f -s - "$H/out/BlueTool"
ls -l "$H/out/BlueTool"
