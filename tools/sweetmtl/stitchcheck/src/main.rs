// SPDX-License-Identifier: MIT
//! stitchcheck SPEC OUT.air LIBRARY.metallib...
//!
//! sweetmtl-runtime's function stitching (runtime/src/stitch.rs) on the Mac: the graph of SPEC (the frontend's text
//! form; specs/ has graphs Core Image made in Spotify) over the stitchable functions of the metallibs (Core Image's
//! ci_stdlib_stitchable.metallib and ci_filters_stitchable.metallib, copied from the phone), written to OUT.air,
//! decoded by the translator, and compiled as a compute pipeline for the a540 profile with the functions linked.
//! `xcrun metal-opt -S OUT.air` (Xcode 15.4, tools/sweetmtl/env.sh) then runs LLVM's verifier over the module.
#[path = "../../runtime/src/stitch.rs"]
mod stitch;

use metal2vulkan::library::Library;
use metal2vulkan::pipeline::{ComputePipelineDescriptor, FunctionDescriptor, LinkedFunction, LinkedFunctions, StageSource};

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 4 {
        eprintln!("usage: stitchcheck SPEC OUT.air LIBRARY.metallib...");
        std::process::exit(64);
    }
    let spec = std::fs::read_to_string(&args[1]).expect("spec");
    let libs: Vec<Vec<u8>> = args[3..].iter().map(|p| std::fs::read(p).expect("metallib")).collect();
    let parsed: Vec<_> = libs.iter().map(|b| metal2vulkan_air::container::parse(b).expect("container")).collect();
    let mut sources = Vec::new();
    for p in &parsed {
        if let metal2vulkan_air::container::Library::Metallib(ml) = p {
            for f in &ml.functions {
                sources.push(stitch::StitchedSource { name: f.name, bitcode: f.bitcode });
            }
        }
    }
    let graphs = stitch::parse_spec(&spec).unwrap_or_else(|e| panic!("{e}"));
    let (bc, linked) = stitch::build(&graphs[0], &sources).unwrap_or_else(|e| panic!("{e}"));
    std::fs::write(&args[2], &bc).expect("write");
    println!("{}: {} bytes, linking {:?}", args[2], bc.len(), linked);
    let mut m = metal2vulkan_air::budget::Meter::new(&metal2vulkan_air::budget::Budget::default());
    if let Err(e) = metal2vulkan_air::decode(&bc, &mut m) {
        eprintln!("decode: {e:?}");
        std::process::exit(1);
    }
    let json = include_str!("../../profile/a540-gallium.json");
    let desc = metal2vulkan::device::DeviceDescription::from_khronos_json(json, None).expect("profile");
    let dev = metal2vulkan::device::Device::new(desc, metal2vulkan::device::DevicePolicy::default()).expect("device");
    let lib = Library::from_air(&bc).expect("library");
    let tlibs: Vec<Library> = libs.iter().map(|b| Library::parse(b).expect("metallib")).collect();
    let mut lf = LinkedFunctions::new();
    for name in &linked {
        let f = tlibs.iter().find_map(|l| l.function(name).ok()).expect("linked function");
        lf.private_functions.push(LinkedFunction::new(f));
    }
    let fd = FunctionDescriptor::new(lib.function(&graphs[0].name).expect("function")).with_linked(lf);
    let cd = ComputePipelineDescriptor::new(StageSource::Function(fd));
    let began = std::time::Instant::now();
    match dev.compile_compute_pipeline(&cd, &metal2vulkan::Budget::standard()) {
        Ok(p) => {
            println!("compiled in {:?}: {:?}", began.elapsed(), p.metal_info);
            println!("requirements: {:?}", p.requirements);
            if let Ok(path) = std::env::var("STITCHCHECK_SPV") {
                let bytes: Vec<u8> = p.stage.spirv.iter().flat_map(|w| w.to_le_bytes()).collect();
                std::fs::write(&path, bytes).expect("spv");
                println!("SPIR-V: {path}");
            }
        }
        Err(e) => {
            eprintln!("compile: {e:?}");
            std::process::exit(2);
        }
    }
}
