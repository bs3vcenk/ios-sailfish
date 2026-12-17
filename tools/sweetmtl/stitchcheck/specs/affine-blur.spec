graph ciKernelMain kernel
node 1 _ci_early_out
in tpig
in buf 0 16 1
node 0 _ci_init_destcoord
in tpig
in buf 0 0 1
in buf 0 16 1
dep 0
node 0 _ci_affine
in buf 0 80 1
in buf 0 96 1
in node 1
dep 0
node 0 _ci_sampler_builder
in tex 1
in smp 0
in buf 0 112 0
in node 2
dep 0
node 0 _gaussianReduce4
in node 3
in buf 0 176 1
in node 2
dep 0
node 0 _ci_write_pixel
in tex 0
in node 4
in tpig
in buf 0 0 1
dep 0
end
