// SPDX-License-Identifier: MIT
//! Metal function stitching (`newLibraryWithStitchedDescriptor:`, and the SPI form Core Image uses,
//! `newLibraryWithDescriptorSPI:`): each graph becomes an AIR module of its own, written here as
//! bitcode, whose function calls the graph's `[[stitchable]]` functions through visible-function
//! references (`<name>.MTL_VISIBLE_FN_REF`, as Metal's compiler writes a call to an `extern`
//! visible function). The translator links the stitchable functions into it when a pipeline is
//! made of it, as it links any visible function (`FunctionDescriptor::linked`).
//!
//! Core Image (iOS 16) makes every program of an image's render graph this way: a compute kernel,
//! `ciKernelMain`, whose graph reads its inputs from the kernel's arguments (buffer 0 at a byte
//! offset, loaded or as a pointer, textures, samplers, the thread position) and calls Core Image's
//! stitchable functions (`ci_stdlib_stitchable.metallib`, `ci_filters_stitchable.metallib`), one
//! node's result an argument of the next; a node marked early-return ends the kernel when it
//! answers true.
//!
//! The graph comes from the frontend as text, one item a line:
//!
//! ```text
//! graph NAME kernel
//! node EARLY FUNCTION        (EARLY: 1 for an early-return node)
//! in tpig                    (thread_position_in_grid)
//! in buf BIND OFFSET DEREF   (DEREF 1: the value at the offset; 0: a pointer to it)
//! in tex INDEX | in smp INDEX | in node N
//! dep N                      (a control dependency)
//! output N
//! end
//! ```
//!
//! The kernel's arguments are the buffers, textures, samplers and builtins the graph names, each
//! typed as the function that takes it types its parameter (a texture's access from the
//! stitching type of that parameter, `metal::texture2d<T, access>`).

use std::collections::BTreeMap;

use metal2vulkan_air as air;
use air::ir::{AddrSpace, FuncId, Type, TypeId};

// ---------------------------------------------------------------------------------------------
// The graph

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Input {
    ThreadPositionInGrid,
    Buffer { bind: u32, offset: u64, deref: bool },
    Texture(u32),
    Sampler(u32),
    Node(usize),
}

#[derive(Clone, Debug)]
pub struct Node {
    pub function: String,
    pub early_return: bool,
    pub inputs: Vec<Input>,
    pub deps: Vec<usize>,
}

#[derive(Clone, Debug)]
pub struct Graph {
    pub name: String,
    pub nodes: Vec<Node>,
    pub output: Option<usize>,
}

/// The graphs of a spec (module docs).
pub fn parse_spec(text: &str) -> Result<Vec<Graph>, String> {
    let mut graphs = Vec::new();
    let mut cur: Option<Graph> = None;
    for (n, line) in text.lines().enumerate() {
        let w: Vec<&str> = line.split_whitespace().collect();
        if w.is_empty() {
            continue;
        }
        let bad = || format!("stitching spec line {}: {line:?}", n + 1);
        let num = |s: &str| s.parse::<u64>().map_err(|_| bad());
        match (w[0], cur.as_mut()) {
            ("graph", None) => {
                if w.len() != 3 {
                    return Err(bad());
                }
                if w[2] != "kernel" {
                    return Err(format!("stitched function {}: a {} graph (only kernels are built)", w[1], w[2]));
                }
                cur = Some(Graph { name: w[1].to_string(), nodes: Vec::new(), output: None });
            }
            ("node", Some(g)) if w.len() == 3 => {
                g.nodes.push(Node { function: w[2].to_string(), early_return: w[1] == "1", inputs: Vec::new(), deps: Vec::new() })
            }
            ("in", Some(g)) => {
                let node = g.nodes.last_mut().ok_or_else(bad)?;
                let input = match &w[1..] {
                    ["tpig"] => Input::ThreadPositionInGrid,
                    ["buf", b, o, d] => Input::Buffer { bind: num(b)? as u32, offset: num(o)?, deref: *d == "1" },
                    ["tex", i] => Input::Texture(num(i)? as u32),
                    ["smp", i] => Input::Sampler(num(i)? as u32),
                    ["node", k] => Input::Node(num(k)? as usize),
                    _ => return Err(format!("stitching spec line {}: input {:?} is not built", n + 1, &w[1..])),
                };
                node.inputs.push(input);
            }
            ("dep", Some(g)) if w.len() == 2 => {
                let k = num(w[1])? as usize;
                g.nodes.last_mut().ok_or_else(bad)?.deps.push(k);
            }
            ("output", Some(g)) if w.len() == 2 => g.output = Some(num(w[1])? as usize),
            ("end", Some(_)) => graphs.push(cur.take().ok_or_else(bad)?),
            _ => return Err(bad()),
        }
    }
    if cur.is_some() {
        return Err("stitching spec: a graph without its end".into());
    }
    Ok(graphs)
}

// ---------------------------------------------------------------------------------------------
// Types as the bitcode writes them (typed pointers, as iOS 16's AIR)

#[derive(Clone, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
enum Ty {
    Void,
    Int(u32),
    Half,
    Float,
    Double,
    Vector(u32, usize),
    Array(u64, usize),
    /// An identified struct: name, body (`None`: opaque), packed.
    Named(String, Option<Vec<usize>>, bool),
    /// A literal struct.
    Literal(Vec<usize>, bool),
    Ptr(usize, u32),
    Func(usize, Vec<usize>),
}

#[derive(Default)]
struct Types {
    list: Vec<Ty>,
}

impl Types {
    fn add(&mut self, t: Ty) -> usize {
        if let Some(i) = self.list.iter().position(|x| *x == t) {
            return i;
        }
        self.list.push(t);
        self.list.len() - 1
    }
    fn named(&mut self, name: &str, body: Option<Vec<usize>>, packed: bool) -> Result<usize, String> {
        if let Some(i) = self.list.iter().position(|x| matches!(x, Ty::Named(n, _, _) if n == name)) {
            let alike = match (&self.list[i], &body) {
                (Ty::Named(_, Some(b), p), Some(f)) => {
                    *p == packed && b.len() == f.len() && b.clone().iter().zip(f).all(|(x, y)| self.same_shape(*x, *y))
                }
                (Ty::Named(_, b, p), f) => b == f && *p == packed,
                _ => false,
            };
            if !alike {
                return Err(format!("struct {name} has two bodies among the stitched functions"));
            }
            return Ok(i);
        }
        self.list.push(Ty::Named(name.to_string(), body, packed));
        Ok(self.list.len() - 1)
    }
    fn get(&self, i: usize) -> &Ty {
        &self.list[i]
    }
    /// Size and alignment in bytes under AIR's data layout (vectors aligned to their size rounded
    /// up to a power of two, as `v96:128:128` and the rest of the layout string state).
    fn layout(&self, i: usize) -> (u64, u64) {
        match self.get(i) {
            Ty::Int(bits) => {
                let b = (u64::from(*bits)).div_ceil(8).next_power_of_two();
                (b, b)
            }
            Ty::Half => (2, 2),
            Ty::Float => (4, 4),
            Ty::Double => (8, 8),
            Ty::Ptr(..) => (8, 8),
            Ty::Vector(n, e) => {
                let bits = u64::from(*n) * self.scalar_bits(*e);
                let bytes = bits.div_ceil(8);
                let align = bytes.next_power_of_two();
                (bytes.div_ceil(align) * align, align)
            }
            Ty::Array(n, e) => {
                let (s, a) = self.layout(*e);
                (s * n, a)
            }
            Ty::Named(_, Some(f), packed) | Ty::Literal(f, packed) => {
                let (mut off, mut align) = (0u64, 1u64);
                for &x in f {
                    let (s, a) = self.layout(x);
                    let a = if *packed { 1 } else { a };
                    off = off.div_ceil(a) * a + s;
                    align = align.max(a);
                }
                (off.div_ceil(align) * align, align)
            }
            _ => (0, 1),
        }
    }
    fn scalar_bits(&self, i: usize) -> u64 {
        match self.get(i) {
            Ty::Int(b) => u64::from(*b),
            Ty::Half => 16,
            Ty::Float => 32,
            Ty::Double => 64,
            Ty::Ptr(..) => 64,
            _ => 0,
        }
    }
    fn field_offsets(&self, i: usize) -> Vec<(u64, usize)> {
        match self.get(i) {
            Ty::Array(n, e) => {
                let (s, _) = self.layout(*e);
                (0..*n).map(|k| (k * s, *e)).collect()
            }
            Ty::Named(_, Some(f), packed) | Ty::Literal(f, packed) => {
                let mut off = 0u64;
                f.iter()
                    .map(|&x| {
                        let (s, a) = self.layout(x);
                        let a = if *packed { 1 } else { a };
                        off = off.div_ceil(a) * a;
                        let at = off;
                        off += s;
                        (at, x)
                    })
                    .collect()
            }
            _ => Vec::new(),
        }
    }
    /// Whether values of `a` and `b` are laid out alike: equal, or pointers into one address
    /// space (the IR the signatures come from keeps no pointee for a struct's pointer field), or
    /// aggregates of such fields.
    fn same_shape(&self, a: usize, b: usize) -> bool {
        if a == b {
            return true;
        }
        match (self.get(a), self.get(b)) {
            (Ty::Ptr(_, x), Ty::Ptr(_, y)) => x == y,
            (Ty::Array(n, x), Ty::Array(m, y)) => n == m && self.same_shape(*x, *y),
            _ => match (self.fields(a), self.fields(b)) {
                (Some(f), Some(g)) if matches!(self.get(a), Ty::Named(..) | Ty::Literal(..))
                    && matches!(self.get(b), Ty::Named(..) | Ty::Literal(..)) =>
                {
                    f.len() == g.len() && f.iter().zip(&g).all(|(x, y)| self.same_shape(*x, *y))
                }
                _ => false,
            },
        }
    }
    /// Give named struct `i` the exact field types `fields` (of its shape), from the parameters
    /// a function expands it into.
    fn refine(&mut self, i: usize, fields: &[usize]) {
        if let Ty::Named(_, Some(f), _) = &mut self.list[i] {
            f.copy_from_slice(fields);
        }
    }
    /// The field (or element) types of a struct or array.
    fn fields(&self, i: usize) -> Option<Vec<usize>> {
        match self.get(i) {
            Ty::Named(_, Some(f), _) | Ty::Literal(f, _) => Some(f.clone()),
            Ty::Array(n, e) => Some(vec![*e; *n as usize]),
            _ => None,
        }
    }
    /// The handle type of a texture or sampler argument: a pointer, or the pointer a one-field
    /// struct wraps.
    fn handle(&self, i: usize) -> Option<usize> {
        match self.get(i) {
            Ty::Ptr(..) => Some(i),
            Ty::Named(_, Some(f), _) | Ty::Literal(f, _) if f.len() == 1 && matches!(self.get(f[0]), Ty::Ptr(..)) => Some(f[0]),
            _ => None,
        }
    }
    /// A handle pointer whose pointee the signatures did not keep (`i8`) as a pointer to the
    /// opaque struct AIR names the resource by.
    fn handle_struct(&mut self, ptr: usize, name: &str) -> Result<usize, String> {
        match self.get(ptr).clone() {
            Ty::Ptr(p, space) if *self.get(p) == Ty::Int(8) => {
                let s = self.named(name, None, false)?;
                Ok(self.add(Ty::Ptr(s, space)))
            }
            _ => Ok(ptr),
        }
    }
    fn is_aggregate(&self, i: usize) -> bool {
        matches!(self.get(i), Ty::Array(..) | Ty::Named(_, Some(_), _) | Ty::Literal(..))
    }
    /// The MSL spelling of a scalar or vector type, for `air.arg_type_name`.
    fn msl_name(&self, i: usize) -> String {
        let scalar = |t: &Ty| match t {
            Ty::Int(1) => "bool",
            Ty::Int(8) => "uchar",
            Ty::Int(16) => "ushort",
            Ty::Int(32) => "uint",
            Ty::Int(64) => "ulong",
            Ty::Half => "half",
            Ty::Float => "float",
            _ => "uint",
        };
        match self.get(i) {
            Ty::Vector(n, e) => format!("{}{n}", scalar(self.get(*e))),
            t => scalar(t).to_string(),
        }
    }
}

// ---------------------------------------------------------------------------------------------
// The stitched functions' signatures, from their own AIR

/// A stitched function as its module declares it.
struct Sig {
    ret: usize,
    params: Vec<usize>,
    /// One per stitched argument, in order.
    args: Vec<ArgShape>,
}

/// One stitched argument: its value's type (what the stitching type's `load_argument` returns)
/// and the LLVM parameters it is passed in: one, or (a struct expanded, as the C ABI expands a
/// small struct) one per field.
struct ArgShape {
    ty: usize,
    first: usize,
    count: usize,
    /// For a texture: the access (0 sample, 1 read, 2 write, 3 read_write) and MSL type name its
    /// stitching type states.
    texture: Option<(u8, String)>,
}

/// One stitched function's AIR (its own module, as a metallib's function table holds it).
pub struct StitchedSource<'a> {
    pub name: &'a str,
    pub bitcode: &'a [u8],
}

fn convert(m: &air::ir::Module, t: TypeId, pointee: Option<TypeId>, out: &mut Types) -> Result<usize, String> {
    let ty = m.types().get(t).ok_or("a type outside the module's table")?;
    let name = |s: Option<air::ir::Sym>| s.and_then(|s| m.symbols().as_str(s)).map(str::to_string);
    Ok(match ty {
        Type::Void => out.add(Ty::Void),
        Type::Int(b) => out.add(Ty::Int(u32::from(*b))),
        Type::Half => out.add(Ty::Half),
        Type::Float => out.add(Ty::Float),
        Type::Double => out.add(Ty::Double),
        Type::Vector { elem, len } => {
            let e = convert(m, *elem, None, out)?;
            out.add(Ty::Vector(*len, e))
        }
        Type::Array { elem, len } => {
            let e = convert(m, *elem, None, out)?;
            out.add(Ty::Array(*len, e))
        }
        Type::Struct { fields, packed, name: n } => {
            let f = fields.iter().map(|&x| convert(m, x, None, out)).collect::<Result<Vec<_>, _>>()?;
            match name(*n) {
                Some(n) => out.named(&n, Some(f), *packed)?,
                None => out.add(Ty::Literal(f, *packed)),
            }
        }
        Type::OpaqueStruct { name: n } => out.named(&name(*n).ok_or("an unnamed opaque struct")?, None, false)?,
        Type::Ptr { space } => {
            let p = match pointee {
                Some(p) => convert(m, p, None, out)?,
                None => out.add(Ty::Int(8)),
            };
            out.add(Ty::Ptr(p, space_raw(*space)))
        }
        other => return Err(format!("a stitched function's parameter of type {other:?}")),
    })
}

fn space_raw(s: AddrSpace) -> u32 {
    s.raw()
}

/// `metal::texture2d<float, access::write>` from a stitching helper's mangled name
/// (`..._stitching_traits_implINS_9texture2dIfLNS_6accessE2EvEEE...`).
fn texture_from_helper(mangled: &str) -> Option<(u8, String)> {
    let at = ["texture", "depth"].iter().filter_map(|k| mangled.find(k)).min()?;
    let rest = &mangled[at..];
    let kind_end = rest.find('I')?;
    let kind = &rest[..kind_end];
    let elem = match rest[kind_end + 1..].chars().next()? {
        'f' => "float",
        'i' => "int",
        'j' => "uint",
        's' => "short",
        't' => "ushort",
        'D' => "half",
        _ => "float",
    };
    let access = rest.find("accessE").and_then(|i| rest[i + 7..].chars().next()).and_then(|c| c.to_digit(10)).unwrap_or(0) as u8;
    let names = ["sample", "read", "write", "read_write"];
    Some((access, format!("{kind}<{elem}, {}>", names.get(access as usize).unwrap_or(&"sample"))))
}

/// AIR's struct for a texture type: `texture2d` -> `texture_2d`, `depth2d_array` -> `depth_2d_array`.
fn handle_name(kind: &str) -> String {
    let (base, rest) = if let Some(r) = kind.strip_prefix("texture") {
        ("texture", r)
    } else if let Some(r) = kind.strip_prefix("depth") {
        ("depth", r)
    } else {
        ("texture", "2d")
    };
    format!("{base}_{rest}")
}

fn signature(src: &StitchedSource<'_>, types: &mut Types) -> Result<Sig, String> {
    let mut meter = air::budget::Meter::new(&air::budget::Budget::default());
    let d = air::decode(src.bitcode, &mut meter).map_err(|e| format!("{}: {e:?}", src.name))?;
    let m = &d.module;
    let f: FuncId = m
        .parts()
        .funcs
        .iter()
        .find(|(_, f)| f.body.is_some() && m.symbols().get(f.name) == Some(src.name.as_bytes()))
        .map(|(id, _)| id)
        .ok_or_else(|| format!("{}: not defined in its module", src.name))?;
    let func = m.func(f).ok_or("function")?;
    let (ret, params) = match m.types().get(func.ty) {
        Some(Type::Function { ret, params, vararg: false }) => (*ret, params.clone()),
        _ => return Err(format!("{}: not a plain function type", src.name)),
    };
    let ret = convert(m, ret, d.pointees.ret(f), types)?;
    let mut ps = Vec::new();
    for (i, &p) in params.iter().enumerate() {
        ps.push(convert(m, p, d.pointees.param(f, i), types)?);
    }
    let stitching = d.abi.visible_functions.iter().find(|v| v.func == f).and_then(|v| v.stitching.clone());
    let mut args = Vec::new();
    match stitching {
        None => {
            for (i, &p) in ps.iter().enumerate() {
                args.push(ArgShape { ty: p, first: i, count: 1, texture: None });
            }
        }
        Some(st) => {
            let mut at = 0usize;
            for a in &st.arguments {
                let load = a.ty.helpers[0].ok_or_else(|| format!("{}: a stitching type without load_argument", src.name))?;
                let lf = m.func(load).ok_or("helper")?;
                let lret = match m.types().get(lf.ty) {
                    Some(Type::Function { ret, .. }) => *ret,
                    _ => return Err(format!("{}: load_argument is not a function", src.name)),
                };
                let ty = convert(m, lret, d.pointees.ret(load), types)?;
                let texture = m.symbols().as_str(lf.name).and_then(texture_from_helper);
                let count = if ps.get(at).is_some_and(|&p| types.same_shape(p, ty)) {
                    1
                } else {
                    let fields = match types.get(ty) {
                        Ty::Named(_, Some(f), _) | Ty::Literal(f, _) => f.clone(),
                        _ => Vec::new(),
                    };
                    let matches = !fields.is_empty()
                        && ps.get(at..at + fields.len()).is_some_and(|p| p.iter().zip(&fields).all(|(a, b)| types.same_shape(*a, *b)));
                    if !matches {
                        return Err(format!("{}: stitched argument {} ({:?}) does not match its parameters", src.name,
                                           args.len(), types.get(ty)));
                    }
                    let exact = ps[at..at + fields.len()].to_vec();
                    types.refine(ty, &exact);
                    fields.len()
                };
                args.push(ArgShape { ty, first: at, count, texture });
                at += count;
            }
            if at != ps.len() {
                return Err(format!("{}: {} parameters for {} stitched arguments", src.name, ps.len(), args.len()));
            }
        }
    }
    Ok(Sig { ret, params: ps, args })
}

// ---------------------------------------------------------------------------------------------
// The bitstream

struct Bits {
    out: Vec<u8>,
    cur: u64,
    n: u32,
    width: u32,
    stack: Vec<(u32, usize)>,
}

impl Bits {
    fn new() -> Bits {
        Bits { out: Vec::new(), cur: 0, n: 0, width: 2, stack: Vec::new() }
    }
    fn emit(&mut self, v: u64, w: u32) {
        debug_assert!(w <= 32);
        self.cur |= (v & ((1u64 << w) - 1)) << self.n;
        self.n += w;
        while self.n >= 32 {
            self.out.extend_from_slice(&(self.cur as u32).to_le_bytes());
            self.cur >>= 32;
            self.n -= 32;
        }
    }
    fn vbr(&mut self, mut v: u64, w: u32) {
        let hi = 1u64 << (w - 1);
        while v >= hi {
            self.emit((v & (hi - 1)) | hi, w);
            v >>= w - 1;
        }
        self.emit(v, w);
    }
    fn align32(&mut self) {
        if self.n > 0 {
            self.emit(0, 32 - self.n);
        }
    }
    fn enter(&mut self, block: u32, width: u32) {
        self.emit(1, self.width);
        self.vbr(u64::from(block), 8);
        self.vbr(u64::from(width), 4);
        self.align32();
        let at = self.out.len();
        self.emit(0, 32);
        self.stack.push((self.width, at));
        self.width = width;
    }
    fn exit(&mut self) {
        self.emit(0, self.width);
        self.align32();
        let (w, at) = self.stack.pop().expect("block");
        let words = ((self.out.len() - at - 4) / 4) as u32;
        self.out[at..at + 4].copy_from_slice(&words.to_le_bytes());
        self.width = w;
    }
    fn record(&mut self, code: u32, ops: &[u64]) {
        self.emit(3, self.width);
        self.vbr(u64::from(code), 6);
        self.vbr(ops.len() as u64, 6);
        for &o in ops {
            self.vbr(o, 6);
        }
    }
    fn chars(&mut self, code: u32, s: &str) {
        let ops: Vec<u64> = s.bytes().map(u64::from).collect();
        self.record(code, &ops);
    }
    /// Define (as this block's first abbreviation, id 4) `[literal code, vbr6 x fields, blob]`
    /// and emit one record through it.
    fn blob_record(&mut self, code: u32, fields: &[u64], blob: &[u8]) {
        self.emit(2, self.width);
        self.vbr(fields.len() as u64 + 2, 5);
        self.emit(1, 1);
        self.vbr(u64::from(code), 8);
        for _ in fields {
            self.emit(0, 1);
            self.emit(2, 3);
            self.vbr(6, 5);
        }
        self.emit(0, 1);
        self.emit(5, 3);
        self.emit(4, self.width);
        for &f in fields {
            self.vbr(f, 6);
        }
        self.vbr(blob.len() as u64, 6);
        self.align32();
        for &b in blob {
            self.emit(u64::from(b), 8);
        }
        self.align32();
    }
    fn finish(mut self) -> Vec<u8> {
        self.align32();
        self.out
    }
}

// ---------------------------------------------------------------------------------------------
// The module

const TRIPLE: &str = "air64-apple-ios16.0.0";
const DATALAYOUT: &str = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Val {
    Global(usize),
    ModConst(usize),
    Param(usize),
    Const(usize),
    Inst(usize),
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum Cst {
    Int(usize, i64),
    Undef(usize),
}

enum Inst {
    Gep { base: Val, index: Val },
    Bitcast { v: Val, to: usize },
    Load { ty: usize, ptr: Val, align: u64 },
    InsertValue { agg: Val, elt: Val, index: u64 },
    ExtractValue { agg: Val, index: u64 },
    Call { fnty: usize, callee: usize, args: Vec<Val> },
    Br { cond: Val, t: u32, f: u32 },
    Jump(u32),
    Ret,
}

enum Md {
    Str(String),
    Value(usize, Val),
    Node(Vec<Option<usize>>),
}

struct Writer {
    types: Types,
    /// Functions: name, function type, defined.
    funcs: Vec<(String, usize, bool)>,
    mod_consts: Vec<Cst>,
    consts: Vec<Cst>,
    insts: Vec<(Inst, Option<usize>)>,
    md: Vec<Md>,
    named: Vec<(String, Vec<usize>)>,
    blocks: u32,
}

impl Writer {
    fn cst(&mut self, c: Cst) -> Val {
        if let Some(i) = self.consts.iter().position(|x| *x == c) {
            return Val::Const(i);
        }
        self.consts.push(c);
        Val::Const(self.consts.len() - 1)
    }
    fn mod_cst(&mut self, c: Cst) -> Val {
        if let Some(i) = self.mod_consts.iter().position(|x| *x == c) {
            return Val::ModConst(i);
        }
        self.mod_consts.push(c);
        Val::ModConst(self.mod_consts.len() - 1)
    }
    fn inst(&mut self, i: Inst, ty: Option<usize>) -> Val {
        self.insts.push((i, ty));
        Val::Inst(self.insts.len() - 1)
    }
    fn md_str(&mut self, s: &str) -> usize {
        if let Some(i) = self.md.iter().position(|x| matches!(x, Md::Str(t) if t == s)) {
            return i;
        }
        self.md.push(Md::Str(s.to_string()));
        self.md.len() - 1
    }
    fn md_i32(&mut self, v: i64) -> usize {
        let i32t = self.types.add(Ty::Int(32));
        let c = self.mod_cst(Cst::Int(i32t, v));
        self.md.push(Md::Value(i32t, c));
        self.md.len() - 1
    }
    fn md_node(&mut self, ops: Vec<Option<usize>>) -> usize {
        self.md.push(Md::Node(ops));
        self.md.len() - 1
    }
    fn md_fn(&mut self, f: usize) -> usize {
        let fnty = self.funcs[f].1;
        let p = self.types.add(Ty::Ptr(fnty, 0));
        self.md.push(Md::Value(p, Val::Global(f)));
        self.md.len() - 1
    }

    /// `ty` loaded from `base` (an `i8 addrspace(2)*`) at byte `offset`: leaves loaded one by one
    /// and aggregates built with `insertvalue`, as Metal's compiler reads a matrix from a buffer.
    fn load_at(&mut self, base: Val, offset: u64, ty: usize) -> Val {
        if self.types.is_aggregate(ty) {
            let mut agg = self.cst(Cst::Undef(ty));
            for (k, (at, ft)) in self.types.field_offsets(ty).into_iter().enumerate() {
                let v = self.load_at(base, offset + at, ft);
                agg = self.inst(Inst::InsertValue { agg, elt: v, index: k as u64 }, Some(ty));
            }
            return agg;
        }
        let ptr = self.address(base, offset, ty);
        let (_, a) = self.types.layout(ty);
        let lowest = if offset == 0 { a } else { 1u64 << offset.trailing_zeros() };
        self.inst(Inst::Load { ty, ptr, align: a.min(lowest) }, Some(ty))
    }
    /// `v` (of type `from`) as type `to`: itself, or, for two structs or arrays of one shape (a
    /// struct each module names its own way: `coreimage::Sampler_h` and `coreimage::Sampler`),
    /// rebuilt field by field.
    fn coerce(&mut self, v: Val, from: usize, to: usize) -> Option<Val> {
        if from == to {
            return Some(v);
        }
        if let (Ty::Ptr(_, a), Ty::Ptr(_, b)) = (self.types.get(from), self.types.get(to)) {
            return (a == b).then(|| self.inst(Inst::Bitcast { v, to }, Some(to)));
        }
        let (ff, tf) = (self.types.fields(from)?, self.types.fields(to)?);
        if ff.len() != tf.len() {
            return None;
        }
        let mut agg = self.cst(Cst::Undef(to));
        for (j, (a, b)) in ff.into_iter().zip(tf).enumerate() {
            let e = self.inst(Inst::ExtractValue { agg: v, index: j as u64 }, Some(a));
            let e = self.coerce(e, a, b)?;
            agg = self.inst(Inst::InsertValue { agg, elt: e, index: j as u64 }, Some(to));
        }
        Some(agg)
    }
    /// A handle (a kernel's texture or sampler argument, of type `handle_ty`) as the stitched
    /// argument's type: the handle itself, or the one-field struct that wraps it
    /// (`metal::texture2d`).
    fn wrap(&mut self, handle: Val, handle_ty: usize, ty: usize) -> Option<Val> {
        if matches!(self.types.get(ty), Ty::Ptr(..)) {
            return self.coerce(handle, handle_ty, ty);
        }
        let field = self.types.fields(ty)?[0];
        let elt = self.coerce(handle, handle_ty, field)?;
        let agg = self.cst(Cst::Undef(ty));
        Some(self.inst(Inst::InsertValue { agg, elt, index: 0 }, Some(ty)))
    }
    /// `base + offset` as a pointer to `pointee` in the constant address space.
    fn address(&mut self, base: Val, offset: u64, pointee: usize) -> Val {
        let i8t = self.types.add(Ty::Int(8));
        let bytes = self.types.add(Ty::Ptr(i8t, 2));
        let at = if offset == 0 {
            base
        } else {
            let i64t = self.types.add(Ty::Int(64));
            let index = self.cst(Cst::Int(i64t, offset as i64));
            self.inst(Inst::Gep { base, index }, Some(bytes))
        };
        let to = self.types.add(Ty::Ptr(pointee, 2));
        if to == bytes {
            at
        } else {
            self.inst(Inst::Bitcast { v: at, to }, Some(to))
        }
    }
}

/// One kernel argument the graph uses.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
enum Arg {
    Buffer(u32),
    Texture(u32),
    Sampler(u32),
    Tpig,
}

/// The AIR bitcode of `graph`'s function, calling `sources` (by name) through visible-function
/// references, and the names of the functions it references (to link).
pub fn build(graph: &Graph, sources: &[StitchedSource<'_>]) -> Result<(Vec<u8>, Vec<String>), String> {
    let mut w = Writer {
        types: Types::default(),
        funcs: Vec::new(),
        mod_consts: Vec::new(),
        consts: Vec::new(),
        insts: Vec::new(),
        md: Vec::new(),
        named: Vec::new(),
        blocks: 1,
    };
    let g = graph;
    let n = g.nodes.len();
    // Order: each node after its inputs and dependencies (the given order when it already is).
    let mut order = Vec::new();
    let mut state = vec![0u8; n];
    fn visit(k: usize, g: &Graph, state: &mut [u8], order: &mut Vec<usize>) -> Result<(), String> {
        match state.get(k) {
            None => return Err(format!("{}: node {k} does not exist", g.name)),
            Some(2) => return Ok(()),
            Some(1) => return Err(format!("{}: the graph has a cycle", g.name)),
            _ => {}
        }
        state[k] = 1;
        let node = &g.nodes[k];
        for i in &node.inputs {
            if let Input::Node(d) = i {
                visit(*d, g, state, order)?;
            }
        }
        for &d in &node.deps {
            visit(d, g, state, order)?;
        }
        state[k] = 2;
        order.push(k);
        Ok(())
    }
    for k in 0..n {
        visit(k, g, &mut state, &mut order)?;
    }

    // Signatures.
    let mut sigs: BTreeMap<String, Sig> = BTreeMap::new();
    for node in &g.nodes {
        if sigs.contains_key(&node.function) {
            continue;
        }
        let src = sources
            .iter()
            .find(|s| s.name == node.function)
            .ok_or_else(|| format!("{}: function {} is not among the descriptor's functions", g.name, node.function))?;
        sigs.insert(node.function.clone(), signature(src, &mut w.types)?);
    }
    for (k, node) in g.nodes.iter().enumerate() {
        let s = &sigs[&node.function];
        if s.args.len() != node.inputs.len() {
            return Err(format!("{}: node {k} gives {} arguments to {} ({} stitched arguments)", g.name, node.inputs.len(),
                               node.function, s.args.len()));
        }
        if node.early_return && *w.types.get(s.ret) != Ty::Int(1) {
            return Err(format!("{}: early-return node {k} ({}) does not return bool", g.name, node.function));
        }
    }

    // The kernel's arguments: each typed as the first argument that takes it (a texture or sampler
    // as the handle a `metal::texture2d` or `metal::sampler` wraps).
    let i8t = w.types.add(Ty::Int(8));
    let bytes = w.types.add(Ty::Ptr(i8t, 2));
    let mut args: BTreeMap<Arg, (usize, u8, String)> = BTreeMap::new();
    for node in &g.nodes {
        let s = &sigs[&node.function];
        for (i, input) in node.inputs.iter().enumerate() {
            let at = &s.args[i];
            let (key, ty) = match input {
                Input::Buffer { bind, .. } => (Arg::Buffer(*bind), bytes),
                Input::Texture(t) => {
                    let h = w.types.handle(at.ty).ok_or_else(|| format!("{}: texture {t} taken as {:?}", g.name, w.types.get(at.ty)))?;
                    let kind = at.texture.as_ref().map_or("texture2d", |(_, n)| n.split('<').next().unwrap_or("texture2d"));
                    (Arg::Texture(*t), w.types.handle_struct(h, &format!("struct._{}_t", handle_name(kind)))?)
                }
                Input::Sampler(t) => {
                    let h = w.types.handle(at.ty).ok_or_else(|| format!("{}: sampler {t} taken as {:?}", g.name, w.types.get(at.ty)))?;
                    (Arg::Sampler(*t), w.types.handle_struct(h, "struct._sampler_t")?)
                }
                Input::ThreadPositionInGrid => (Arg::Tpig, at.ty),
                Input::Node(_) => continue,
            };
            let (access, tname) = match (&key, &at.texture) {
                (Arg::Texture(_), Some((a, name))) => (*a, name.clone()),
                (Arg::Texture(_), None) => (0, "texture2d<float, sample>".to_string()),
                _ => (0, String::new()),
            };
            match args.get_mut(&key) {
                None => {
                    args.insert(key, (ty, access, tname));
                }
                Some(e) => {
                    if e.0 != ty {
                        return Err(format!("{}: {:?} is taken as two types", g.name, key));
                    }
                    if e.1 != access {
                        e.1 = 3;
                    }
                }
            }
        }
    }
    let arg_list: Vec<(Arg, (usize, u8, String))> = args.into_iter().collect();
    let arg_index = |a: &Arg| arg_list.iter().position(|(k, _)| k == a).expect("argument");

    // Functions: the kernel, then one reference stub per stitched function.
    let void = w.types.add(Ty::Void);
    let kty = w.types.add(Ty::Func(void, arg_list.iter().map(|(_, (t, _, _))| *t).collect()));
    w.funcs.push((g.name.clone(), kty, true));
    let mut stub_of: BTreeMap<String, usize> = BTreeMap::new();
    let mut linked = Vec::new();
    for (name, s) in &sigs {
        let fty = w.types.add(Ty::Func(s.ret, s.params.clone()));
        stub_of.insert(name.clone(), w.funcs.len());
        w.funcs.push((format!("{name}.MTL_VISIBLE_FN_REF"), fty, false));
        linked.push(name.clone());
    }

    // The body.
    let mut result: Vec<Option<Val>> = vec![None; n];
    let mut exits = Vec::new();
    for &k in &order {
        let node = &g.nodes[k];
        let s = &sigs[&node.function];
        let mut call_args = Vec::new();
        for (i, input) in node.inputs.iter().enumerate() {
            let at = &s.args[i];
            let v = match input {
                Input::Buffer { bind, offset, deref } => {
                    let base = Val::Param(arg_index(&Arg::Buffer(*bind)));
                    if *deref {
                        w.load_at(base, *offset, at.ty)
                    } else {
                        let pointee = match w.types.get(at.ty) {
                            Ty::Ptr(p, 2) => *p,
                            other => return Err(format!("{}: node {k} passes a buffer address as {other:?}", g.name)),
                        };
                        w.address(base, *offset, pointee)
                    }
                }
                Input::Texture(_) | Input::Sampler(_) => {
                    let key = match input {
                        Input::Texture(t) => Arg::Texture(*t),
                        Input::Sampler(t) => Arg::Sampler(*t),
                        _ => unreachable!(),
                    };
                    let i = arg_index(&key);
                    w.wrap(Val::Param(i), arg_list[i].1 .0, at.ty)
                        .ok_or_else(|| format!("{}: node {k} takes {key:?} as {:?}", g.name, w.types.get(at.ty)))?
                }
                Input::ThreadPositionInGrid => Val::Param(arg_index(&Arg::Tpig)),
                Input::Node(d) => {
                    let ds = &sigs[&g.nodes[*d].function];
                    let r = result[*d].ok_or_else(|| format!("{}: node {d} has no value", g.name))?;
                    w.coerce(r, ds.ret, at.ty)
                        .ok_or_else(|| format!("{}: node {k} takes node {d}'s {:?} as {:?}", g.name, w.types.get(ds.ret), w.types.get(at.ty)))?
                }
            };
            // Onto the parameters: the value itself, or each field of an expanded struct.
            let shape_err = || format!("{}: node {k}'s argument {i} does not fit {}'s parameters", g.name, node.function);
            if at.count == 1 && w.types.same_shape(s.params[at.first], at.ty) {
                let c = w.coerce(v, at.ty, s.params[at.first]).ok_or_else(shape_err)?;
                call_args.push(c);
            } else {
                let fields = w.types.fields(at.ty).ok_or_else(shape_err)?;
                for j in 0..at.count {
                    let pty = s.params[at.first + j];
                    let f = w.inst(Inst::ExtractValue { agg: v, index: j as u64 }, Some(fields[j]));
                    let c = w.coerce(f, fields[j], pty).ok_or_else(shape_err)?;
                    call_args.push(c);
                }
            }
        }
        let fty = w.funcs[stub_of[&node.function]].1;
        let has = *w.types.get(s.ret) != Ty::Void;
        let r = w.inst(Inst::Call { fnty: fty, callee: stub_of[&node.function], args: call_args }, has.then_some(s.ret));
        if has {
            result[k] = Some(r);
        }
        if node.early_return {
            let next = w.blocks;
            w.blocks += 1;
            exits.push(w.insts.len());
            w.inst(Inst::Br { cond: r, t: u32::MAX, f: next }, None);
        }
    }
    let exit = if exits.is_empty() {
        None
    } else {
        let e = w.blocks;
        w.blocks += 1;
        w.inst(Inst::Jump(e), None);
        Some(e)
    };
    for i in exits {
        if let (Inst::Br { t, .. }, _) = &mut w.insts[i] {
            *t = exit.expect("exit");
        }
    }
    w.inst(Inst::Ret, None);

    // Metadata, as Metal's compiler writes it for a kernel (tools/sweetmtl/README.md, stitching).
    fn st(w: &mut Writer, ops: &mut Vec<Option<usize>>, x: &str) {
        let i = w.md_str(x);
        ops.push(Some(i));
    }
    fn int(w: &mut Writer, ops: &mut Vec<Option<usize>>, v: i64) {
        let i = w.md_i32(v);
        ops.push(Some(i));
    }
    let mut arg_nodes = Vec::new();
    for (i, (a, (ty, access, tname))) in arg_list.iter().enumerate() {
        let mut ops = Vec::new();
        int(&mut w, &mut ops, i as i64);
        match a {
            Arg::Buffer(b) => {
                st(&mut w, &mut ops, "air.buffer");
                st(&mut w, &mut ops, "air.location_index");
                int(&mut w, &mut ops, i64::from(*b));
                int(&mut w, &mut ops, 1);
                st(&mut w, &mut ops, "air.read");
                st(&mut w, &mut ops, "air.address_space");
                int(&mut w, &mut ops, 2);
                st(&mut w, &mut ops, "air.arg_type_size");
                int(&mut w, &mut ops, 1);
                st(&mut w, &mut ops, "air.arg_type_align_size");
                int(&mut w, &mut ops, 1);
                st(&mut w, &mut ops, "air.arg_type_name");
                st(&mut w, &mut ops, "uchar");
                st(&mut w, &mut ops, "air.arg_name");
                st(&mut w, &mut ops, &format!("b{b}"));
            }
            Arg::Texture(t) => {
                st(&mut w, &mut ops, "air.texture");
                st(&mut w, &mut ops, "air.location_index");
                int(&mut w, &mut ops, i64::from(*t));
                int(&mut w, &mut ops, 1);
                st(&mut w, &mut ops, ["air.sample", "air.read", "air.write", "air.read_write"][usize::from(*access).min(3)]);
                st(&mut w, &mut ops, "air.arg_type_name");
                let tname = match tname.rfind(", ") {
                    Some(at) if *access == 3 => format!("{}, read_write>", &tname[..at]),
                    _ => tname.clone(),
                };
                st(&mut w, &mut ops, &tname);
                st(&mut w, &mut ops, "air.arg_name");
                st(&mut w, &mut ops, &format!("t{t}"));
            }
            Arg::Sampler(t) => {
                st(&mut w, &mut ops, "air.sampler");
                st(&mut w, &mut ops, "air.location_index");
                int(&mut w, &mut ops, i64::from(*t));
                int(&mut w, &mut ops, 1);
                st(&mut w, &mut ops, "air.arg_type_name");
                st(&mut w, &mut ops, "sampler");
                st(&mut w, &mut ops, "air.arg_name");
                st(&mut w, &mut ops, &format!("s{t}"));
            }
            Arg::Tpig => {
                st(&mut w, &mut ops, "air.thread_position_in_grid");
                st(&mut w, &mut ops, "air.arg_type_name");
                let name = w.types.msl_name(*ty);
                st(&mut w, &mut ops, &name);
                st(&mut w, &mut ops, "air.arg_name");
                st(&mut w, &mut ops, "gid");
            }
        }
        arg_nodes.push(Some(w.md_node(ops)));
    }
    let kfn = w.md_fn(0);
    let empty = w.md_node(Vec::new());
    let argl = w.md_node(arg_nodes);
    let kernel = w.md_node(vec![Some(kfn), Some(empty), Some(argl)]);
    w.named.push(("air.kernel".into(), vec![kernel]));
    let mut opts = Vec::new();
    for o in ["air.compile.denorms_disable", "air.compile.fast_math_enable", "air.compile.framebuffer_fetch_enable"] {
        let s = w.md_str(o);
        opts.push(w.md_node(vec![Some(s)]));
    }
    w.named.push(("air.compile_options".into(), opts));
    let mut refs = Vec::new();
    for (name, &f) in &stub_of {
        let tag = w.md_str("air.visible_function_reference");
        let fv = w.md_fn(f);
        let nm = w.md_str(name);
        refs.push(w.md_node(vec![Some(tag), Some(fv), Some(nm)]));
    }
    w.named.push(("air.visible_function_references".into(), refs));
    let mut flags = Vec::new();
    for (name, v) in [("air.max_device_buffers", 31), ("air.max_constant_buffers", 31), ("air.max_threadgroup_buffers", 31),
                      ("air.max_textures", 128), ("air.max_read_write_textures", 8), ("air.max_samplers", 16)] {
        let mut ops = Vec::new();
        int(&mut w, &mut ops, 7);
        st(&mut w, &mut ops, name);
        int(&mut w, &mut ops, v);
        flags.push(w.md_node(ops));
    }
    w.named.push(("llvm.module.flags".into(), flags));
    let (a, b, c) = (w.md_i32(2), w.md_i32(5), w.md_i32(0));
    let version = w.md_node(vec![Some(a), Some(b), Some(c)]);
    w.named.push(("air.version".into(), vec![version]));
    let metal = w.md_str("Metal");
    let (a, b, c) = (w.md_i32(3), w.md_i32(0), w.md_i32(0));
    let lang = w.md_node(vec![Some(metal), Some(a), Some(b), Some(c)]);
    w.named.push(("air.language_version".into(), vec![lang]));

    Ok((write(&w), linked))
}

// ---------------------------------------------------------------------------------------------
// Serialization

fn write(w: &Writer) -> Vec<u8> {
    let mut b = Bits::new();
    for c in b"BC\xC0\xDE" {
        b.emit(u64::from(*c), 8);
    }
    // IDENTIFICATION
    b.enter(13, 5);
    b.chars(1, "LLVM");
    b.record(2, &[0]);
    b.exit();

    let mut strtab = Vec::new();
    b.enter(8, 3);
    b.record(1, &[2]);
    // Types, in a definition order with every element before its aggregate.
    let order = type_order(&w.types);
    let tid = |t: usize| order.iter().position(|&x| x == t).expect("type") as u64;
    b.enter(17, 4);
    b.record(1, &[order.len() as u64]);
    for &t in &order {
        match w.types.get(t) {
            Ty::Void => b.record(2, &[]),
            Ty::Float => b.record(3, &[]),
            Ty::Double => b.record(4, &[]),
            Ty::Half => b.record(10, &[]),
            Ty::Int(bits) => b.record(7, &[u64::from(*bits)]),
            Ty::Vector(n, e) => b.record(12, &[u64::from(*n), tid(*e)]),
            Ty::Array(n, e) => b.record(11, &[*n, tid(*e)]),
            Ty::Ptr(p, s) => b.record(8, &[tid(*p), u64::from(*s)]),
            Ty::Func(r, ps) => {
                let mut ops = vec![0, tid(*r)];
                ops.extend(ps.iter().map(|&p| tid(p)));
                b.record(21, &ops);
            }
            Ty::Literal(f, packed) => {
                let mut ops = vec![u64::from(*packed)];
                ops.extend(f.iter().map(|&x| tid(x)));
                b.record(18, &ops);
            }
            Ty::Named(name, body, packed) => {
                b.chars(19, name);
                match body {
                    None => b.record(6, &[0]),
                    Some(f) => {
                        let mut ops = vec![u64::from(*packed)];
                        ops.extend(f.iter().map(|&x| tid(x)));
                        b.record(20, &ops);
                    }
                }
            }
        }
    }
    b.exit();
    b.chars(2, TRIPLE);
    b.chars(3, DATALAYOUT);
    b.chars(5, "air.externally_defined");
    for (name, ty, defined) in &w.funcs {
        let off = strtab.len() as u64;
        strtab.extend_from_slice(name.as_bytes());
        // [strtab offset, size, type, cc, isproto, linkage, paramattr, alignment, section,
        //  visibility, gc, unnamed_addr, prologue, dllstorage, comdat, prefix, personality, dso_local]
        let section = if *defined { 0 } else { 1 };
        let unnamed = if *defined { 0 } else { 2 };
        b.record(8, &[off, name.len() as u64, tid(*ty), 0, u64::from(!*defined), 0, 0, 0, section, 0, 0, unnamed, 0, 0, 0, 0, 0, 0]);
    }
    let nglobals = w.funcs.len();
    // Module constants (the metadata's integers).
    write_constants(&mut b, &w.types, &w.mod_consts, &tid);
    // Metadata: strings first, then the other records in creation order.
    let strings: Vec<usize> = (0..w.md.len()).filter(|&i| matches!(w.md[i], Md::Str(_))).collect();
    let others: Vec<usize> = (0..w.md.len()).filter(|&i| !matches!(w.md[i], Md::Str(_))).collect();
    let mut md_id = vec![0u64; w.md.len()];
    for (k, &i) in strings.iter().chain(others.iter()).enumerate() {
        md_id[i] = k as u64;
    }
    b.enter(15, 4);
    if !strings.is_empty() {
        let mut lens = Bits::new();
        let mut chars = Vec::new();
        for &i in &strings {
            if let Md::Str(s) = &w.md[i] {
                lens.vbr(s.len() as u64, 6);
                chars.extend_from_slice(s.as_bytes());
            }
        }
        let mut blob = lens.finish();
        let offset = blob.len() as u64;
        blob.extend_from_slice(&chars);
        b.blob_record(35, &[strings.len() as u64, offset], &blob);
    }
    let value_id = |v: Val| -> u64 {
        match v {
            Val::Global(i) => i as u64,
            Val::ModConst(i) => (nglobals + i) as u64,
            _ => unreachable!("module metadata names only globals and module constants"),
        }
    };
    for &i in &others {
        match &w.md[i] {
            Md::Value(t, v) => b.record(2, &[tid(*t), value_id(*v)]),
            Md::Node(ops) => {
                let ops: Vec<u64> = ops.iter().map(|o| o.map_or(0, |x| md_id[x] + 1)).collect();
                b.record(3, &ops);
            }
            Md::Str(_) => {}
        }
    }
    for (name, ops) in &w.named {
        b.chars(4, name);
        let ops: Vec<u64> = ops.iter().map(|&x| md_id[x]).collect();
        b.record(10, &ops);
    }
    b.exit();

    // The kernel's body.
    let nparams = match w.types.get(w.funcs[0].1) {
        Ty::Func(_, p) => p.len(),
        _ => 0,
    };
    let base = nglobals + w.mod_consts.len();
    let first_const = base + nparams;
    let first_inst = first_const + w.consts.len();
    let mut inst_id = vec![0usize; w.insts.len()];
    let mut next = first_inst;
    for (i, (_, ty)) in w.insts.iter().enumerate() {
        inst_id[i] = next;
        if ty.is_some() {
            next += 1;
        }
    }
    let abs = |v: Val| -> usize {
        match v {
            Val::Global(i) => i,
            Val::ModConst(i) => nglobals + i,
            Val::Param(i) => base + i,
            Val::Const(i) => first_const + i,
            Val::Inst(i) => inst_id[i],
        }
    };
    b.enter(12, 4);
    b.record(1, &[u64::from(w.blocks)]);
    write_constants(&mut b, &w.types, &w.consts, &tid);
    let mut cur = first_inst;
    for (inst, ty) in &w.insts {
        let rel = |v: Val| (cur - abs(v)) as u64;
        match inst {
            Inst::Gep { base, index } => b.record(43, &[1, tid(w.types.add_lookup(Ty::Int(8))), rel(*base), rel(*index)]),
            Inst::Bitcast { v, to } => b.record(3, &[rel(*v), tid(*to), 11]),
            Inst::Load { ty, ptr, align } => b.record(20, &[rel(*ptr), tid(*ty), u64::from(align.trailing_zeros()) + 1, 0]),
            Inst::InsertValue { agg, elt, index } => b.record(27, &[rel(*agg), rel(*elt), *index]),
            Inst::ExtractValue { agg, index } => b.record(26, &[rel(*agg), *index]),
            Inst::Call { fnty, callee, args } => {
                let mut ops = vec![0, 1 << 15, tid(*fnty), rel(Val::Global(*callee))];
                ops.extend(args.iter().map(|&a| rel(a)));
                b.record(34, &ops);
            }
            Inst::Br { cond, t, f } => b.record(11, &[u64::from(*t), u64::from(*f), rel(*cond)]),
            Inst::Jump(t) => b.record(11, &[u64::from(*t)]),
            Inst::Ret => b.record(10, &[]),
        }
        if ty.is_some() {
            cur += 1;
        }
    }
    b.exit();
    b.exit();

    b.enter(23, 3);
    b.blob_record(1, &[], &strtab);
    b.exit();
    b.finish()
}

impl Types {
    fn add_lookup(&self, t: Ty) -> usize {
        self.list.iter().position(|x| *x == t).expect("type")
    }
}

fn write_constants(b: &mut Bits, types: &Types, consts: &[Cst], tid: &dyn Fn(usize) -> u64) {
    if consts.is_empty() {
        return;
    }
    b.enter(11, 4);
    let mut cur_ty = usize::MAX;
    for c in consts {
        let t = match c {
            Cst::Int(t, _) | Cst::Undef(t) => *t,
        };
        if t != cur_ty {
            b.record(1, &[tid(t)]);
            cur_ty = t;
        }
        match c {
            Cst::Int(_, v) => {
                let e = if *v >= 0 { (*v as u64) << 1 } else { ((-*v) as u64) << 1 | 1 };
                b.record(4, &[e]);
            }
            Cst::Undef(_) => b.record(3, &[]),
        }
    }
    let _ = types;
    b.exit();
}

/// Every type after the types it is made of (a pointer's pointee too, except through a named
/// struct, which may be referred to before its body).
fn type_order(types: &Types) -> Vec<usize> {
    let mut order = Vec::new();
    let mut seen = vec![false; types.list.len()];
    fn visit(t: usize, types: &Types, seen: &mut [bool], order: &mut Vec<usize>) {
        if seen[t] {
            return;
        }
        seen[t] = true;
        match types.get(t) {
            Ty::Vector(_, e) | Ty::Array(_, e) | Ty::Ptr(e, _) => visit(*e, types, seen, order),
            Ty::Func(r, ps) => {
                visit(*r, types, seen, order);
                for &p in ps {
                    visit(p, types, seen, order);
                }
            }
            Ty::Literal(f, _) | Ty::Named(_, Some(f), _) => {
                for &x in f {
                    visit(x, types, seen, order);
                }
            }
            _ => {}
        }
        order.push(t);
    }
    for t in 0..types.list.len() {
        visit(t, types, &mut seen, &mut order);
    }
    order
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn spec() {
        let g = parse_spec("graph ciKernelMain kernel\nnode 1 _ci_early_out\nin tpig\nin buf 0 16 1\nnode 0 f\nin node 0\ndep 0\nend\n").unwrap();
        assert_eq!(g.len(), 1);
        assert_eq!(g[0].nodes[1].inputs, vec![Input::Node(0)]);
    }

    #[test]
    fn helper_texture() {
        assert_eq!(texture_from_helper("_ZN5metal22_stitching_traits_implINS_9texture2dIfLNS_6accessE2EvEEE13load_argumentEPv"),
                   Some((2, "texture2d<float, write>".to_string())));
    }
}
