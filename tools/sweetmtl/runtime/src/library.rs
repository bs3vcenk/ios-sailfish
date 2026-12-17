// SPDX-License-Identifier: MIT
//! `Library` and `Function` (`MTLLibrary`, `MTLFunction`): the translator's library, parsed once;
//! functions are compiled when a pipeline is made of them.

use crate::device::Device;
use crate::error::{invalid, Error};
use metal2vulkan::library::FunctionConstantValues;
use metal2vulkan::metal::FunctionType;
use metal2vulkan::pipeline::{FunctionDescriptor, LinkedFunction, LinkedFunctions};
use metal2vulkan::Budget;

/// `MTLLibrary`.
#[derive(Clone)]
pub struct Library {
    pub(crate) device: Device,
    pub(crate) library: metal2vulkan::library::Library,
    /// A stitched library's functions link these (`crate::stitch`); empty otherwise.
    pub(crate) linked: LinkedFunctions,
}

impl Device {
    /// A library of a translator library made by the caller (`Library::from_air`, `parse`).
    pub fn new_library_with_compile_library(&self, library: metal2vulkan::library::Library) -> Library {
        Library { device: self.clone(), library, linked: LinkedFunctions::default() }
    }

    /// `newLibraryWithData:error:`: a metallib or AIR module.
    pub fn new_library_with_data(&self, bytes: &[u8]) -> Result<Library, Error> {
        Ok(Library { device: self.clone(), library: metal2vulkan::library::Library::parse(bytes)?, linked: LinkedFunctions::default() })
    }

    /// `newLibraryWithStitchedDescriptor:error:` (and Core Image's `newLibraryWithDescriptorSPI:error:`): the graph of
    /// `spec` (`crate::stitch`) as a library of one function, which links `functions` (by name) when a pipeline is made.
    pub fn new_library_with_stitched_graph(&self, spec: &str, functions: &[Function]) -> Result<Library, Error> {
        let graphs = crate::stitch::parse_spec(spec).map_err(Error::Invalid)?;
        let graph = match graphs.as_slice() {
            [g] => g,
            _ => return Err(crate::error::not_yet(format!("a stitched library of {} graphs", graphs.len()))),
        };
        let mut sources = Vec::new();
        let containers: Vec<_> = functions
            .iter()
            .map(|f| metal2vulkan_air::container::parse(f.function.library().bytes()).map_err(|e| Error::Invalid(format!("{e:?}"))))
            .collect::<Result<_, _>>()?;
        for (f, c) in functions.iter().zip(&containers) {
            let name = f.name();
            let bitcode = match c {
                metal2vulkan_air::container::Library::Metallib(ml) => {
                    ml.functions.iter().find(|x| x.name == name).map(|x| x.bitcode)
                }
                metal2vulkan_air::container::Library::Module(m) => Some(m.bytes),
            };
            let bitcode = bitcode.ok_or_else(|| Error::Invalid(format!("stitched function {name} is not in its library")))?;
            sources.push((name, bitcode));
        }
        let sources: Vec<crate::stitch::StitchedSource<'_>> =
            sources.iter().map(|(n, b)| crate::stitch::StitchedSource { name: n.as_str(), bitcode: b }).collect();
        let (bitcode, names) = crate::stitch::build(graph, &sources).map_err(Error::Invalid)?;
        let mut linked = LinkedFunctions::default();
        for name in names {
            let f = functions.iter().find(|f| f.name() == name).expect("a referenced function");
            let mut l = LinkedFunction::new(f.function.clone());
            l.constants = f.constants.clone();
            linked.private_functions.push(l);
        }
        let library = metal2vulkan::library::Library::from_air(&bitcode)?;
        Ok(Library { device: self.clone(), library, linked })
    }
}

impl Library {
    /// `functionNames`, in the library's order.
    pub fn function_names(&self) -> Vec<String> {
        self.library.functions().map(|f| f.name.to_string()).collect()
    }

    /// `newFunctionWithName:`.
    pub fn new_function_with_name(&self, name: &str) -> Result<Function, Error> {
        Ok(Function {
            device: self.device.clone(),
            function: self.library.function(name)?,
            constants: FunctionConstantValues::defaults(),
            linked: self.linked.clone(),
        })
    }

    /// `newFunctionWithName:constantValues:error:`.
    pub fn new_function_with_name_constant_values(&self, name: &str, values: &FunctionConstantValues)
                                                  -> Result<Function, Error> {
        Ok(Function { device: self.device.clone(), function: self.library.function(name)?, constants: values.clone(),
                      linked: self.linked.clone() })
    }

    pub fn device(&self) -> Device {
        self.device.clone()
    }
}

/// `MTLFunction`.
#[derive(Clone)]
pub struct Function {
    pub(crate) device: Device,
    pub(crate) function: metal2vulkan::library::Function,
    pub(crate) constants: FunctionConstantValues,
    /// What a stitched function links (`Library::linked`).
    pub(crate) linked: LinkedFunctions,
}

impl Function {
    /// The translator's descriptor of the function with its constant values.
    pub fn function_descriptor(&self) -> FunctionDescriptor {
        let mut d = FunctionDescriptor::new(self.function.clone()).with_linked(self.linked.clone());
        d.constants = self.constants.clone();
        d
    }

    /// `functionType`, as the translator states the function.
    pub fn function_type(&self) -> Result<FunctionType, Error> {
        let properties = self.function.properties(&Budget::standard())?;
        Ok(properties.function_type())
    }

    pub fn name(&self) -> String {
        self.function.info().name.to_string()
    }

    pub fn device(&self) -> Device {
        self.device.clone()
    }
}

#[allow(dead_code)]
fn _unused() -> Error {
    invalid("")
}
