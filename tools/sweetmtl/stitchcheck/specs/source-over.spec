graph ciKernelMain kernel
node 1 _ci_early_out
in tpig
in buf 0 16 1
node 0 _ci_init_destcoord
in tpig
in buf 0 0 1
in buf 0 16 1
dep 0
node 0 _ci_read_pixel
in tex 1
in smp 0
in node 1
in buf 0 80 1
dep 0
node 0 _ci_read_pixel
in tex 2
in smp 1
in node 1
in buf 0 128 1
dep 0
node 0 _srcOver
in node 2
in node 3
in node 1
dep 0
node 0 _ci_unpremul
in node 4
in node 1
dep 0
node 0 _ci_lin_to_srgb
in node 5
in node 1
dep 0
node 0 _ci_premul
in node 6
in node 1
dep 0
node 0 _ci_clamp_to_alpha
in node 7
in node 1
dep 0
node 0 _ci_write_pixel
in tex 0
in node 8
in tpig
in buf 0 0 1
dep 0
end
