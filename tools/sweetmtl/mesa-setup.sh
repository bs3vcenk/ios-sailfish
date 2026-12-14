#!/bin/sh
# Mesa for the Metal stack, in trees of its own (research/mesa-mtl, built in research/mesa-ios-mtl):
# a git worktree of research/mesa at mesa-26.3.0 with tools/sweetgl/mesa.patch (what sweetgl runs on),
# mesa-texture-barrier.patch (framebuffer fetch inside a batch when rendering to memory; from ios-taimen's
# sweetgl) and m0/mesa-a5xx-ir3.patch (four a5xx ir3 paths GL ES never takes). sweetgl's tree stays as it is.
#   tools/sweetmtl/mesa-setup.sh          make the worktree if missing, apply the patches, configure
set -e
H=$(cd "$(dirname "$0")" && pwd)
R=$(cd "$H/../.." && pwd)
M=$R/research/mesa-mtl
if [ ! -e "$M/.git" ]; then
	git -C "$R/research/mesa" worktree add --detach "$M" mesa-26.3.0
	for p in "$R/tools/sweetgl/mesa.patch" "$H/mesa-texture-barrier.patch" "$H/m0/mesa-a5xx-ir3.patch"; do
		echo "applying $(basename "$p")"
		(cd "$M" && patch -p1 --no-backup-if-mismatch < "$p")
	done
fi
SWEET_MESA_SRC=$M SWEET_MESA_BUILD=$R/research/mesa-ios-mtl sh "$R/tools/sweetgl/mesa-setup.sh" "$@"
