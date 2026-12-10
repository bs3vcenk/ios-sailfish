#!/bin/sh
# Configure Mesa (research/mesa, + tools/sweetgl/mesa.patch) for iOS 16 arm64:
# gallium freedreno + GLES, no window system, no LLVM -> research/mesa-ios.
# mesa.patch is made against Mesa 26.3.0 (git tag mesa-26.3.0); meson, mako,
# pyyaml and packaging in research/tools/venv, bison >= 3 and flex in
# research/tools/bin (macOS's own bison 2.3 cannot build Mesa's parsers).
set -e
R=$(cd "$(dirname "$0")/../.." && pwd)
export DEVELOPER_DIR=$R/research/xcode15/Xcode.app/Contents/Developer
export PATH=$R/research/tools/venv/bin:$R/research/tools/bin:$PATH
cd "$R/research/mesa"
tag=$(git describe --tags --exact-match 2>/dev/null || true)
[ "$tag" = mesa-26.3.0 ] || echo "warning: research/mesa is at '${tag:-untagged}', mesa.patch is for mesa-26.3.0" >&2
# ios-cross.txt names the toolchain by absolute path: @ROOT@ is this checkout.
sed "s#@ROOT@#$R#g" "$R/tools/sweetgl/ios-cross.txt" > "$R/research/ios-cross.txt"
rm -rf ../mesa-ios
meson setup ../mesa-ios --cross-file "$R/research/ios-cross.txt" \
	--buildtype=release -Db_ndebug=true -Ddefault_library=static \
	-Dplatforms= -Degl=disabled -Dglx=disabled -Dgbm=disabled \
	-Dgallium-drivers=freedreno -Dvulkan-drivers= -Dfreedreno-kmds=msm \
	-Dllvm=disabled -Dgles1=disabled -Dgles2=enabled -Dopengl=true \
	-Dzstd=disabled -Dzlib=disabled -Dexpat=disabled -Dxmlconfig=disabled \
	-Dvalgrind=disabled -Dlibunwind=disabled -Dlmsensors=disabled \
	-Dbuild-tests=false -Dshader-cache=disabled -Dperfetto=false \
	-Dgallium-va=disabled -Dgallium-rusticl=false -Dtools= \
	-Dhtml-docs=disabled -Ddisplay-info=disabled -Dteflon=false "$@"
