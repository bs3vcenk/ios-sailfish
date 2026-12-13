# ios-sailfish

**Apple's iOS 16.7.16 running on a Google Pixel 1 (`sailfish`, Snapdragon 821), with GPU-accelerated graphics.**

This project ports Apple's open-source XNU kernel (xnu-8796, the iOS 16 generation) to the first Google Pixel and runs the **unmodified iOS 16.7.16 (20H392) userland of the iPhone 8** on it: launchd, the system daemons, backboardd, SpringBoard and the stock apps. It is a fork of [dipa-studio/ios-sweet](https://github.com/dipa-studio/ios-sweet), which brought the same kernel up on a Redmi Note 10 Pro; that history is kept, and the Pixel work starts at the commit "tools: granule-probe, 16K page check for other phones".

> Experimental, not a usable phone OS. Many things are missing or stubbed (see below) and Apple's security model is mostly switched off. It installs into the `userdata` partition and so **erases Android's user data**.

## Status (2026-12-13)

- Boots from `fastboot boot` to the lock screen in **about 20 seconds**.
- **GPU acceleration on the Adreno 530**: CoreAnimation's own OpenGL ES renderer runs on Mesa's freedreno driver, through our own kernel GPU driver.
- Display updates **up to 60 Hz**. The GPU scales each frame onto the panel and the display flips between two buffers, so there is no tearing and no CPU copy. The UI animates at **56–58 frames/s** (home screen page swipes 56, Settings scrolling 57–58, measured with the tracer below at the standard clocks; 35 and 45 before patch 0203), and at 57–58 in both with the on-demand clock boost. What is left is CPU time, not the GPU (10–20 % busy): backboardd's render thread needs about 11 ms per frame on average and about 17 ms in the middle of a home screen page swipe, and an app's main thread sometimes more than one frame, e.g. SpringBoard for the first frames of a page swipe.
- Lock screen, home screen, App Library, Control Center, notification center, Settings, the stock iOS 16 wallpaper with its layered artwork, and **all stock Apple apps** (Weather, Calendar, Clock, Mail, Notes, Maps, Music, Calculator, Files, ...).
- Touchscreen, power / volume buttons, **real battery percentage and charging**.
- **Brightness control and display sleep**: the Control Center / Settings slider, and the screen fades out on lock and back in on wake.
- **Photos, Music, Podcasts and Health open** (patch 0204: the sandbox stand-in issues the extension tokens that tccd attaches to every privacy grant; before, Photos' assetsd aborted and Music crashed at launch).
- **Location Services**: apps ask for permission and get a position from Wi-Fi positioning (Weather names the city). No GPS. Needs Bluetooth up (`sailfishbt=1`): without it bluetoothd crash-loops and locationd hangs behind it.
- **HEIC images decode** (patches 0210-0214): iOS's software HEVC decoder was there all along; our IOSurface stood in its way. All 16 stock wallpaper HEIC files decode on the phone and match the same files decoded on a Mac to within 2 levels per channel.
- **Video plays in Safari** (patch 0215 and `sweetgl`): 640x360 H.264 and HEVC test clips play with the right picture; H.264 held 30 frames/s with none dropped in the best run, with more drops when the SoC is thermally throttled or two clips decode at once. No sound yet.
- **The speaker works** (patch 0209): iOS's sounds play through the audio DSP (ADSP) and the TFA9891 amplifier.
  It needs the phone's own ADSP firmware (`adsp.mdt`, `adsp.b02`-`b09` from the modem partition) in
  `/usr/standalone/firmware/sailfish-audio/` on the iOS root; without it there is no sound and nothing else changes.
  The level is capped 20 dB under full scale (`sailfishaudiobelow`, eighths of a dB), because the amplifier runs
  without its speaker protection. `sailfishaudio=0` turns sound off. No microphones, no earpiece, no headphone output yet.
- **USB link to a computer** (patches 0206, 0208; boot-arg `sweetusb=2`): the phone is a USB Ethernet adapter (CDC ECM, high speed) with its own DHCP server, so macOS and Windows need no setup (computer 192.168.7.1, phone 192.168.7.2). Over it: the kernel log live from the first line (TCP 5141), and remote control (TCP 5144): taps, swipes, keys, a screenshot in under a second, and a restart into the boot loader. `tools/phonectl.py` is the computer side. The link is up about 6 seconds after `fastboot boot`.
- **Wi-Fi**: the Settings Wi-Fi page lists networks, joins WPA2 networks with a password, forgets and rejoins; iOS gets its address by DHCP and Safari loads pages.

## What works

| Area | State |
| --- | --- |
| Boot | Stock Pixel bootloader → `fastboot boot` of our shim → XNU. Nothing is flashed to boot partitions |
| CPU | All 4 Kryo cores via PSCI (1228 / 1363 MHz; `sweetiboost=1824 sweetiboostpwr=1478` raises the clocks only while the screen is touched or animating, and only below the first thermal step; the permanent `sweetboost=1824 sweetboostpwr=1478` and turbo to 1594 / 2150 MHz with `sweetturbo=1` run hot), 16K pages, GICv3 with device interrupts, timers |
| Memory | 2 GB (the upper DDR bank), DDR clocked to 1804 MHz through the RPM |
| Storage | Own UFS host driver; the iOS root is a journaled HFS+ volume in `userdata`, read/write |
| iOS userland | Real iPhone 8 16.7.16 root filesystem, cryptexes and shared cache (the userland is ARMv8.0-clean, so it runs on Kryo) |
| GPU | Adreno 530 at 600 MHz: power, clocks, SMMU, CP microcode, zap shader via TrustZone; buffer objects and command submission for user space. Mesa (freedreno, GLES 3.1) runs inside backboardd as `sweetgl.dylib`, behind an EAGL shim that CoreAnimation's GL renderer uses as if it were Apple's |
| Display | Command-mode Samsung panel through the MDP: iOS sees an iPhone 8 panel (750×1334 @2x), scaled (bilinear, on the GPU) to 1080×1920; double-buffered, up to 60 Hz |
| Brightness / sleep | iOS's CoreBrightness drives a kernel `AppleARMBacklight`, which sends the panel's DCS brightness command (0x51) through the DSI command FIFO between frames; display sleep blanks the layer mixer (black = pixels off on the AMOLED panel) |
| Touch | Synaptics RMI4 over I²C (BLSP QUP), rails switched on through the RPM, interrupt-driven, delivered as HID digitizer events |
| Wi-Fi | QCA6174 over PCIe: own driver for firmware download (BMI), copy engines, HTC/WMI/HTT, scan, WPA2-PSK (CCMP) with our own 4-way and group-key handshake, rejoin after the AP drops us, interrupt-driven data path. To iOS it is an Apple80211 interface (`en0`), so wifid, configd and the Settings page drive it as on an iPhone |
| Buttons | Power, volume up, volume down = **Home** (PMIC/TLMM), as HID keys |
| Battery | Fuel gauge readout and charging at 1.5 A (PMI8994) |
| Device identity | iPhone 8 (`iPhone10,1` / `D20AP`), Home-button UI |
| Activation | mobileactivationd's own "Hactivation" path, chosen through device-tree security status. No Apple servers involved |

## What does not work (yet)

- **No Bluetooth, cellular, microphones, camera, sensors, GPS, Touch ID or SEP.**
- **Wi-Fi is WPA2-PSK only** (no WPA3, enterprise or open networks yet); 5 GHz is scanned passively, and turning Wi-Fi off does not power the chip down.
- **No hardware video decoder.** HEIC images and video (H.264, HEVC) decode in software (see Status), so large or high-bitrate video will be slow. The root build still converts the stock wallpapers' HEIC layers to PNG (`tools/wallpaper-heic2png.sh`); that step predates the fix and has not been retired yet.
- **No Metal.** CoreAnimation falls back to its OpenGL ES renderer, which is what runs on the GPU. Apps that need Metal do not work.
- **No thermal management:** keep turbo off for normal use.
- **Security is off:** permissive code signing (AMFI) and sandbox policies, a stub AppleKeyStore, no data protection. Do not put anything personal on it.

## How it boots

```
Pixel bootloader (aboot, unlocked)
  -> fastboot boot pixel-boot.img             (temporary; nothing is flashed to boot)
     -> shim: stops the watchdog, loads the payload appended to the kernel image
        -> XNU Mach-O + generated Apple Device Tree (ADT) + boot-args + GPU firmware
           -> XNU -> UFS driver -> HFS+ root in the userdata partition
              -> dyld + shared cache -> launchd -> daemons -> backboardd (+ sweetgl.dylib) + SpringBoard
```

There is no serial console. The kernel log goes to a persistent 4 MiB ring at the end of `userdata` and to the RAM console (pstore) that survives a warm reset; both are read from TWRP (`tools/sweet-log-pull.sh`). With `sweetusb=2` the same log also streams over the USB cable while the phone runs (`tools/phonectl.py log`).

## How to do it yourself

You need a Google Pixel 1 (`sailfish`) with an **unlocked bootloader**, a Mac with Xcode 15.4 and the KDK 13.5 (for the kernel build), and [TWRP for sailfish](https://dl.twrp.me/sailfish/) (booted temporarily, never flashed). **Everything on `userdata` is lost.** Bootloaders, recovery, modem and persist are never touched. Keep your partition backups and any device dumps out of git (`.gitignore` covers `backup/`, `research/`, `logs/`).

Host tools besides Xcode 15.4 (unpacked at `research/xcode15/Xcode.app`; it runs from there, also on newer macOS) and the KDK (at `research/kdk/KDK_13.5_22G74.kdk`), all from Homebrew: `bash` (5.x, for the build script), `gum`, `jq`, `cmake`, `ninja`, `lzfse` (to unwrap the IPSW device tree), `aarch64-elf-gcc` and `aarch64-elf-binutils` (the shim), and `bison` and `flex` linked into `research/tools/bin` (macOS's bison 2.3 cannot build Mesa). Meson, mako, pyyaml and packaging go into a venv at `research/tools/venv`. Mesa is `research/mesa` at tag `mesa-26.3.0` with `tools/sweetgl/mesa.patch` applied.

1. **Kernel:** `tools/xnu-build-local.sh xnu/out-local-NNNN` builds XNU with all patches in `xnu/patches/` (blacktop/darwin-xnu-build, Xcode 15.4 and KDK 13.5 unpacked in `research/`).
2. **iOS root:** download the iPhone 8 IPSW `iPhone_4.7_P3_16.7.16_20H392` and build the image with `sudo tools/mkiosroot-mac.sh OS.dmg SYSTEMOS.dmg APPOS.dmg ios16-root.img`. Before flashing, attach it read-write on the Mac (`hdiutil attach -imagekey diskimage-class=CRawDiskImage ios16-root.img`) and add what the build script does not do yet:
   - the GL library: build it with `tools/sweetgl/build.sh` and copy `tools/sweetgl/out/sweetgl.dylib` to `/usr/lib/sweetgl.dylib` (mode 755);
   - the stock apps: move every app from `/private/var/staged_system_apps` into `/Applications` (iOS's own first-boot install of them fails on code signing here);
   - the stock wallpapers: `tools/wallpaper-heic2png.sh MOUNTED_ROOT`.

   Then detach it, convert it with `tools/img2simg.py` and flash it with `fastboot flash userdata`. The first boot takes a few minutes longer while iOS builds its caches.
3. **Firmware:** the Adreno 530 microcode (`a530_pm4.fw`, `a530_pfp.fw`, without their 4-byte headers), the zap shader (`a530_zap.mdt` + `.b02`) and the QCA6174 Wi-Fi files (`otp30.bin`, `qwlan30.bin`, `bdwlan30.bin`, `.b80`, `.b82`) come from the phone's own vendor partition. They are not in this repository.
4. **Boot image:** `tools/mkadt.py ADT --pixel1` (needs the iPhone 8 device tree `d20ap` from the IPSW), then

   ```sh
   python3 tools/mkpayload.py KERNEL ADT payload --cmdline "$ARGS" \
       --blob GPU-PM4=pm4.bin --blob GPU-PFP=pfp.bin \
       --blob GPU-ZAP-MDT=a530_zap.mdt --blob GPU-ZAP-SEG=a530_zap.b02 \
       --blob WLAN-OTP=otp30.bin --blob WLAN-FW=qwlan30.bin --blob WLAN-BDF=bdwlan30.bin \
       --blob WLAN-BDF-80=bdwlan30.b80 --blob WLAN-BDF-82=bdwlan30.b82
   WDT_SECS=0 shim/build-pixel.sh STOCK_BOOT.img payload     # -> shim/out/pixel-boot.img
   fastboot boot shim/out/pixel-boot.img
   ```

   with the boot-args in use:

   ```
   debug=0xc serial=3 cpus=4 keepsyms=1 -noprogress sweetusb=2 rd=ufsroot0 unentitled_ios_sim_launch=1
   ignition_level=1 wdt_test=no_user_checkin ufsrw=1 rootrw=1 launchd_unsecure_cache=1 wdt=-1
   sweetfb_noconsole=1 sweetsample=- sweetnull=backboardd cs_enforcement_disable=1 sweetprof=-
   sweetgpu=8 sweetgpuclk=600 sweetddr=1804 sweetenv=backboardd:DYLD_INSERT_LIBRARIES=/usr/lib/sweetgl.dylib
   sailfishwlan=1
   ```

   Optional: `sweettherm_up=950 sweettherm_down=880` lets the SoC run hotter before the thermal governor slows the clocks (defaults 85 / 78 °C; the hard limit stays at 100 °C and the chip resets itself near 110 °C). On a heat-soaked phone, 60 s of page swipes had 46% of the frames at the full rate instead of 15%, peaking at 94 °C instead of 84 °C; the case gets hotter and charging is capped above 95 °C.

   Optional: `sweetiboost=1824 sweetiboostpwr=1478` (CPU clocks up while the UI moves: about 57–58 frames/s instead of 56–58, at the price of heat; 15–20 s of continuous animation can reach 85 °C, where the boost ends until the SoC has cooled). Boot-args are limited to 608 bytes; longer command lines are cut off silently. Join a network from Settings (or add `sailfishssid=` / `sailfishpsk=` to join at boot).

5. **Logs and control:** with `sweetusb=2` and the phone on a USB cable: `tools/phonectl.py wait`, then `tools/phonectl.py log OUT.txt` (kernel log from boot on, live), `tools/phonectl.py shot OUT.png`, `tap X Y`, `swipe`, `home`, and `tools/phonectl.py fastboot` to get back to the boot loader for the next image. Coordinates are 750 x 1334, as in the bench scripts. After a hang or panic the log is still in the ring: boot TWRP (`fastboot boot twrp.img`), then `tools/sweet-log-pull.sh OUT.txt`.

## Repository layout

| Path | Contents |
| --- | --- |
| `xnu/patches/` | Kernel patches, applied in order on top of xnu-8796 (`0079`+ are the Pixel port) |
| `shim/` | The boot shim (`build-pixel.sh`, `pixel.c`, console, pstore) |
| `tools/mkadt.py`, `tools/mkpayload.py` | Apple Device Tree generator and kernel payload packer |
| `tools/sweetgl/` | `sweetgl.dylib`: Mesa freedreno + libdrm/msm emulation over the kernel GPU driver + the EAGL shim for CoreAnimation (Mesa itself is fetched and built by `mesa-setup.sh`) |
| `tools/sweet-trace/` | Performance tooling for the tracer in the kernel (see below): `dump-pull.py` fetches traces and screenshots from the phone, `trace.py` / `swipes.py` / `events.py` analyse them, `bench/std.txt` is the standard touch script |
| `tools/gpu-shaders/`, `tools/ir3asm/` | Hand-written Adreno compute shaders used by the kernel (frame scaling, self-tests) and their assembler |
| `tools/phonectl.py` | Computer side of the USB link: live kernel log, taps, swipes, keys, screenshots, restart into the boot loader |
| `tools/mkiosroot*.sh`, `tools/sweet-root-tweaks.py` | iOS root image builder and the userland changes it needs |

## Notable kernel pieces

- `bsd/dev/sweet_gpu.c`, `iokit/Kernel/arm/SweetGPU.cpp`: Adreno 530 bring-up and a msm-style buffer/submit interface for user space.
- `iokit/Kernel/arm/SweetSurface.cpp`, `SweetFramebuffer.cpp`: IOSurface and IOMobileFramebuffer (`AppleCLCD`) as backboardd expects them; GPU present into double-buffered panel memory.
- `bsd/dev/sweet_rpm.c`: talks to the RPM like Linux (GLINK, smd-rpm) for regulators, clocks, DDR and the memory rail.
- `bsd/dev/sailfish_wlan.c`, `iokit/Kernel/arm/SailfishWLAN.cpp`: the QCA6174 Wi-Fi driver and its Apple80211 / IONetworking face for wifid and configd (Apple's IONetworkingFamily is staged into the kernel by `xnu/patches/0175-stage-ionetworking.sh`).
- `bsd/dev/sweet_ufs.c`, `sweet_keys.c`, `sweet_touch.c`, `sweet_perf.c`: storage, buttons, touch, CPU clocks.
- `bsd/dev/sweet_usb.c`: the DWC3 controller as a USB Ethernet device (polled, no interrupt), a DHCP server for the computer's end, the kernel log over TCP and the remote-control service.
- `bsd/dev/sweet_sample.c`, `osfmk/arm64/sleh.c`: a tracer (1 kHz samples with user stacks on all CPUs, context switches, frame / touch / GPU submit events) and a scripted touch benchmark, for finding where frame time goes.

## Measuring frame rate

The kernel can replay a touch script and record what every CPU does meanwhile. Pack a script as payload blob `BENCH` (`--blob BENCH=tools/sweet-trace/bench/std.txt`; commands: `wait`, `tap`, `swipe`, `drag`, `key`, `trace 1|0`, `dump`, `shot`, `stat`, `cpubench`, `fastboot`, `repeat N` … `end`, coordinates in iOS pixels). `trace 1` starts the tracer, `dump` writes the trace to a raw area at the end of `userdata` (before the log ring, outside the HFS+ volume), `shot` stores a screenshot there, `stat LABEL` prints frame statistics to the kernel log, `fastboot` reboots into the bootloader. Then, from TWRP:

```
tools/sweet-trace/dump-pull.py OUT            # traces and screenshots
tools/sweet-trace/trace.py OUT --tag 0 --kernel xnu/out-local-NNNN/kernel.development.sweet --tree backboardd
tools/sweet-trace/swipes.py OUT 0             # the first frames after each touch-down
```

`trace.py` prints frames per second while animating, CPU time per frame for each thread, which thread a late frame waited for, and call trees (`dsc-syms.py` makes the symbol table of the shared cache). Wait a few minutes after boot before measuring: iOS's first-boot work keeps the cores busy and the SoC hot.

What 0203 found and removed, per frame of a home screen swipe: about 15 GPU submits, each of which made the kernel flush every page of every buffer it listed (the pmap never clears the modified bit of wired mappings; a third of the render thread), a software SHA-256 signature on every Mach message, and a kernel call that always fails for every image CoreAnimation binds. `sweetgl.dylib` now flushes before a framebuffer-fetch draw only when that draw overlaps pixels drawn since the last flush (`SWEETGL_FBTRACK=0` turns that off) and answers the image call itself (`SWEETGL_WRAP=1` passes it on). `mesa.patch` lets freedreno merge render passes into one kernel submit although their buffers are shared ones, up to 6 command buffers at a time: about 4 submits per frame are left. (Merging a whole frame into one submit is slower: the GPU then starts only when the CPU is done, and the frame waits for it.)

## Credits

- [dipa-studio/ios-sweet](https://github.com/dipa-studio/ios-sweet): the original XNU-on-Qualcomm port this builds on.
- [Mesa](https://mesa3d.org/) / freedreno: the open-source Adreno driver that renders iOS here.
- [MakrSas/ios-topaz](https://github.com/MakrSas/ios-topaz): the IOAcceleratorES and IOKit-quiesce findings behind the faster boot.
- Apple's open-source XNU, and [blacktop/darwin-xnu-build](https://github.com/blacktop/darwin-xnu-build) for building it.

iOS itself is Apple's and is not distributed here: you build the root from Apple's own IPSW.
