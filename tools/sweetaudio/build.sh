#!/bin/zsh
# tools/sweetaudio/build.sh: SweetAudio.driver (CoreAudio HAL plug-in: Speaker, Hawking,
# Actuator, Codec devices; the Actuator's samples go to /dev/sweet-haptic, xnu 0201).
# Source: xaxaapple/ios-sweet userspace/audio, after HackiOS userland/src/audio_plugin.c (MIT).
set -e
H=${0:A:h}
R=${H:h:h}
export DEVELOPER_DIR=$R/research/xcode15/Xcode.app/Contents/Developer
O=$H/out/SweetAudio.driver
mkdir -p $O
xcrun -sdk iphoneos clang -arch arm64 -miphoneos-version-min=16.0 -O2 -Wall -Wextra -Wno-unused-parameter \
  -bundle -framework CoreFoundation -o $O/SweetAudio $H/sweet_audio_plugin.c
cp $H/Info.plist $O/Info.plist
plutil -lint $O/Info.plist >/dev/null
codesign -f -s - --pagesize 4096 $O/SweetAudio
print "$O: $(stat -f %z $O/SweetAudio) bytes"
