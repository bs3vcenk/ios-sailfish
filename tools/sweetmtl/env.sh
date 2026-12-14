# Sourced by the sweetmtl build scripts: the toolchains this checkout keeps under research/ (Xcode 15.4 with the
# iPhoneOS 17.5 SDK as sweetgl uses it, meson and bison, and a Rust toolchain with the aarch64-apple-ios target:
#   RUSTUP_HOME=research/tools/rust/rustup CARGO_HOME=research/tools/rust/cargo \
#     sh rustup-init.sh -y --no-modify-path --profile minimal -t aarch64-apple-ios
# ). Nothing is installed outside the checkout.
SWEETMTL_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/../.." && pwd)
export DEVELOPER_DIR=$SWEETMTL_ROOT/research/xcode15/Xcode.app/Contents/Developer
export RUSTUP_HOME=$SWEETMTL_ROOT/research/tools/rust/rustup
export CARGO_HOME=$SWEETMTL_ROOT/research/tools/rust/cargo
export PATH=$CARGO_HOME/bin:$SWEETMTL_ROOT/research/tools/venv/bin:$SWEETMTL_ROOT/research/tools/bin:$PATH
