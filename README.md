# ios-sailfish

**Apple's iOS 16.7.16 running on a Google Pixel 1 (`sailfish`, Snapdragon 821), with GPU-accelerated graphics.**

This project ports Apple's open-source XNU kernel (xnu-8796, the iOS 16 generation) to the first Google Pixel and runs the **unmodified iOS 16.7.16 (20H392) userland of the iPhone 8** on it: launchd, the system daemons, backboardd, SpringBoard and the stock apps. It is a fork of [dipa-studio/ios-sweet](https://github.com/dipa-studio/ios-sweet), which brought the same kernel up on a Redmi Note 10 Pro; that history is kept, and the Pixel work starts at the commit "tools: granule-probe, 16K page check for other phones".

> Experimental, not a usable phone OS. Many things are missing or stubbed (see below) and Apple's security model is mostly switched off. It installs into the `userdata` partition and so **erases Android's user data**.

## Status (2026-12-17)

- Boots from `fastboot boot` to the lock screen in **about 20 seconds**.
- **GPU acceleration on the Adreno 530**: CoreAnimation's own OpenGL ES renderer runs on Mesa's freedreno driver, through our own kernel GPU driver.
- Display updates **up to 60 Hz**. The GPU scales each frame onto the panel and the display flips between two buffers, so there is no tearing and no CPU copy. The UI animates at **56–58 frames/s** in home screen page swipes and Settings scrolling (35 and 45 before patch 0203). Since patch 0219 the heavy transitions hold the display's pace too: in the Control Center test of "Measuring frame rate" below, **96 % of the frames reach the panel one refresh after the last** (59 % before), 91–94 % in the Today view test (53 % before) and 98 % while Settings scrolls (95 % before). What is left is CPU time in Apple's own code on the app's main thread, and heat: after about half a minute of animation without a pause the SoC is at its thermal limit and the clocks go down. Neither is the GPU (about 25 % busy) or our render path: see "What still misses 60 frames/s" below.
- Lock screen, home screen, App Library, Control Center, notification center, Settings, the stock iOS 16 wallpaper with its layered artwork, and **all stock Apple apps** (Weather, Calendar, Clock, Mail, Notes, Maps, Music, Calculator, Files, ...).
- Touchscreen, power / volume buttons, **real battery percentage and charging**.
- **Brightness control and display sleep**: the Control Center / Settings slider, and the screen fades out on lock and back in on wake.
- **Photos, Music, Podcasts and Health open** (patch 0204: the sandbox stand-in issues the extension tokens that tccd attaches to every privacy grant; before, Photos' assetsd aborted and Music crashed at launch).
- **Location Services**: apps ask for permission and get a position from Wi-Fi positioning (Weather names the city). No GPS. Needs Bluetooth up (`sailfishbt=1`): without it bluetoothd crash-loops and locationd hangs behind it.
- **HEIC images decode** (patches 0210-0214): iOS's software HEVC decoder was there all along; our IOSurface stood in its way. All 16 stock wallpaper HEIC files decode on the phone and match the same files decoded on a Mac to within 2 levels per channel.
- **Video plays in Safari** (patch 0215 and `sweetgl`): 640x360 H.264 and HEVC test clips play with the right picture; H.264 held 30 frames/s with none dropped in the best run, with more drops when the SoC is thermally throttled or two clips decode at once. No sound yet.
- **Bluetooth audio (A2DP)**: a paired speaker (tested: Sony SRS-XG300) plays iOS's audio, AAC at about 32 KB/s over the 3 Mbaud UART (patch 0202). It played with dropouts while Wi-Fi was on, because the QCA6174's Wi-Fi and Bluetooth share the 2.4 GHz radio and our Wi-Fi driver kept 802.11 power save off, so the Wi-Fi firmware could not ask the access point to hold its frames while Bluetooth transmits. Patch 0228 turns station power save on once connected, as Linux's ath10k does; with it the stream plays clean with Wi-Fi on (switching it off live on the same connection brought the dropouts back). `sailfishwlanps=0` or `sysctl kern.sailfish_wlanps=0` turns it off.
- **The speaker works** (patch 0209): iOS's sounds play through the audio DSP (ADSP) and the TFA9891 amplifier.
- **Metal for the apps on a list** (patches 0223, 0224 and `tools/sweetmtl`, from ios-taimen): Maps draws its map, with labels, the location dot and its controls, pans, and shows Look Around. Spotify runs on it too: Core Image's programs, which iOS 16 builds with Metal function stitching, are written as shader modules by the runtime and linked by the translator. The apps named in `/private/var/sweetmtl/clients` get a Metal device that runs on Mesa's freedreno driver; backboardd and SpringBoard keep the OpenGL ES renderer. A hung GPU is reset and restarted by the kernel (4 ms in the test) instead of staying off until the next boot. Boot-arg `sweetmtl=1`.
  It needs the phone's own ADSP firmware (`adsp.mdt`, `adsp.b02`-`b09` from the modem partition) in
  `/usr/standalone/firmware/sailfish-audio/` on the iOS root; without it there is no sound and nothing else changes.
  The level is capped 20 dB under full scale (`sailfishaudiobelow`, eighths of a dB), because the amplifier runs
  without its speaker protection. `sailfishaudio=0` turns sound off. No microphones, no earpiece, no headphone output yet.
- **USB link to a computer** (patches 0206, 0208; boot-arg `sweetusb=2`): the phone is a USB Ethernet adapter (CDC ECM, high speed) with its own DHCP server, so macOS and Windows need no setup (computer 192.168.7.1, phone 192.168.7.2). Over it: the kernel log live from the first line (TCP 5141), and remote control (TCP 5144): taps, swipes, keys, a screenshot in under a second, and a restart into the boot loader. `tools/phonectl.py` is the computer side. The link is up about 6 seconds after `fastboot boot`.
- **SSH and Sileo** (`tools/jb`): the Procursus "rootless" distribution lives under `/var/jb` (nothing in the system tree is replaced), launchd starts OpenSSH 8 seconds after boot, and logins are by key only: `ssh root@192.168.7.2` over the USB link, or the phone's Wi-Fi address. Sileo is on the home screen, lists the Procursus repository (1,273 packages) and installs from it; `apt` and `dpkg` work in the shell. No tweak injection (ElleKit is not installed). See "SSH and Sileo" below.
- **Wi-Fi**: the Settings Wi-Fi page lists networks, joins WPA2 networks with a password, forgets and rejoins; iOS gets its address by DHCP and Safari loads pages.

## What works

| Area | State |
| --- | --- |
| Boot | Stock Pixel bootloader → `fastboot boot` of our shim → XNU. Nothing is flashed to boot partitions |
| CPU | All 4 Kryo cores via PSCI. 1228 / 1363 MHz when idle; while the screen is touched, after a button press and while frames keep coming, the full 1594 / 2150 MHz as long as the SoC is cool enough (1478 / 1824 MHz from 6 °C below the boost's ceiling, nothing extra at the ceiling: `sweettherm_up`, or 5 °C below `sweettherm_hard` if that is lower; `sweetiboost=MHZ sweetiboostpwr=MHZ` for other clocks, `sweetiboost=0` for none; the permanent `sweetboost=` and `sweetturbo=1` run hot). The scheduler knows the two fast cores: backboardd's display thread has CPU 3, the main thread of a foreground app has first call on CPU 2 (`sweetsched=0` turns that off). 16K pages, GICv3 with device interrupts, timers |
| Memory | 2 GB (the upper DDR bank), DDR clocked to 1804 MHz through the RPM |
| Storage | Own UFS host driver; the iOS root is a journaled HFS+ volume in `userdata`, read/write |
| iOS userland | Real iPhone 8 16.7.16 root filesystem, cryptexes and shared cache (the userland is ARMv8.0-clean, so it runs on Kryo) |
| GPU | Adreno 530 at 600 MHz: power, clocks, SMMU, CP microcode, zap shader via TrustZone; buffer objects and command submission for user space. Mesa (freedreno, GLES 3.1) runs inside backboardd as `sweetgl.dylib`, behind an EAGL shim that CoreAnimation's GL renderer uses as if it were Apple's |
| Display | Command-mode Samsung panel through the MDP: iOS sees an iPhone 8 panel (750×1334 @2x), scaled (bilinear, on the GPU) to 1080×1920; double-buffered, up to 60 Hz |
| Brightness / sleep | iOS's CoreBrightness drives a kernel `AppleARMBacklight`, which sends the panel's DCS brightness command (0x51) through the DSI command FIFO between frames; display sleep blanks the layer mixer (black = pixels off on the AMOLED panel) |
| Touch | Synaptics RMI4 over I²C (BLSP QUP), rails switched on through the RPM, interrupt-driven, delivered as HID digitizer events |
| Wi-Fi | QCA6174 over PCIe: own driver for firmware download (BMI), copy engines, HTC/WMI/HTT, scan, WPA2-PSK (CCMP) with our own 4-way and group-key handshake, rejoin after the AP drops us, interrupt-driven data path. To iOS it is an Apple80211 interface (`en0`), so wifid, configd and the Settings page drive it as on an iPhone |
| Buttons | Power, volume up, volume down = **Home** (PMIC/TLMM), as HID keys |
| Battery | Fuel gauge readout and charging at 1.5 A (PMI8994; since xnu 0227 the input limit is the driver's whatever port the charger detects: before, on a computer's port it could stay at 100 mA and the phone lost charge while plugged in) |
| Device identity | iPhone 8 (`iPhone10,1` / `D20AP`), Home-button UI |
| Activation | mobileactivationd's own "Hactivation" path, chosen through device-tree security status. No Apple servers involved |

## What does not work (yet)

- **Bluetooth is pairing and A2DP audio only** (no hands-free calls, no microphone over Bluetooth). **No cellular, microphones, camera, sensors, GPS, Touch ID or SEP.**
- **Wi-Fi joins could stall without an address** until patch 0229: wifid asks the driver for the network it is on, and the driver answered from the newest scan only. locationd scans every few seconds, a scan that missed the access point made wifid see "not associated", and it never started DHCP. The driver now keeps the joined network's record.
- **Wi-Fi is WPA2-PSK only** (no WPA3, enterprise or open networks yet); 5 GHz is scanned passively, and turning Wi-Fi off does not power the chip down.
- **No hardware video decoder.** HEIC images and video (H.264, HEVC) decode in software (see Status), so large or high-bitrate video will be slow. The root build still converts the stock wallpapers' HEIC layers to PNG (`tools/wallpaper-heic2png.sh`); that step predates the fix and has not been retired yet.
- **Metal is partial.** Only apps on the plug-in's client list get a device, and only Maps and Spotify (a TrollStore install; it feels laggy) have been run on it. Photos is left off the list: given a device it draws an empty grid (its shaders need features the runtime lacks), and without one it works as before. Weather's animated backgrounds, Safari's WebGL and third-party apps are untested; CoreAnimation itself still renders with OpenGL ES.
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

   The CPU clocks go up to 2150 / 1594 MHz while the UI moves (patch 0219; before, only with `sweetiboost=1824 sweetiboostpwr=1478`). Animation without a pause heats the SoC: the higher clocks end at the boost's ceiling (see the CPU row above) until it has cooled by 7 °C, and animations then run at the idle clocks or, at `sweettherm_up`, at the thermal steps below them. `sweetiboost=0` turns the boost off. For the first 75 s after boot the clocks are at 1824 / 1478 MHz under the same conditions (patch 0217, `sweetbootboost=SECONDS`, 0 = off): every daemon starts then, and the wallpaper is there sooner. Boot-args are limited to 608 bytes; longer command lines are cut off silently. Join a network from Settings (or add `sailfishssid=` / `sailfishpsk=` to join at boot).

5. **Logs and control:** with `sweetusb=2` and the phone on a USB cable: `tools/phonectl.py wait`, then `tools/phonectl.py log OUT.txt` (kernel log from boot on, live), `tools/phonectl.py shot OUT.png`, `tap X Y`, `swipe`, `home`, and `tools/phonectl.py fastboot` to get back to the boot loader for the next image. Coordinates are 750 x 1334, as in the bench scripts. After a hang or panic the log is still in the ring: boot TWRP (`fastboot boot twrp.img`), then `tools/sweet-log-pull.sh OUT.txt`.

## SSH and Sileo

What a jailbreak leaves on an iPhone 8 with iOS 16, without the jailbreak: the kernel here already runs any signed-by-anyone binary with the entitlements of its own signature, so the [Procursus](https://github.com/ProcursusTeam/Procursus) "rootless" bootstrap, OpenSSH and [Sileo](https://github.com/Sileo/Sileo) run as they are. Everything is under `/var/jb`; outside it there are three files: one job in `/System/Library/xpc/launchd.plist` (the plist as it was is kept beside it as `launchd-pre-jb.plist`), the empty marker `/cores/jbloader`, and the log `/var/log/sailfish-jb.log`. Nothing downloaded is in this repository.

```sh
tools/jb/stage.py OUT --launchd PHONE_LAUNCHD_PLIST     # downloads, checks, builds OUT/slim.install
#   boot once with the archive (mkboot INSTALL=OUT/slim.install): sshd is up on that same boot
tools/jb/install.sh OUT                                 # the rest, over SSH (USB link)
```

1. **`stage.py`** fetches the bootstrap (20 MB), the package index and five packages (OpenSSH 9.7p1, Sileo 2.5.1). The bootstrap and the index are checked against Procursus' signing key with `gpg`, the packages against the index. `PHONE_LAUNCHD_PLIST` is the phone's own `/System/Library/xpc/launchd.plist` (`tools/hfsread.py DEV /System/Library/xpc/launchd.plist OUT` from TWRP). The public key that may log in is `~/.ssh/id_ed25519.pub` or `id_rsa.pub` (`--key`).
2. **First stage:** the phone has no shell and no way to take a file, except the kernel's boot-time installer (patch 0201). `slim.install` (12 MB, 53 entries) is sshd, `sh`, `tar` and a dozen tools with their libraries as plain files, the key, and the launchd job `com.sailfish.jb`, which runs `/var/jb/etc/rc.sailfish` as root at every boot. The installer writes before launchd reads its plist, so sshd runs on the very boot that installs it.
3. **`install.sh`** sends the bootstrap tar through SSH and unpacks it on the phone with the phone's `tar`, so owners, set-user-ID bits and links are Procursus' own; then `setup.sh` runs there: the bootstrap's first-run script, `dpkg -i` of OpenSSH and Sileo, `uicache` for the icon. From the next boot on `rc.sailfish` hands the daemons that packages ship in `/var/jb/Library/LaunchDaemons` to launchd (`launchctl bootstrap`), sshd among them, listening on ports 22 and 2222.

What had to be found out:

- **sshd:** it must be started by its absolute path, and Procursus' build has no user to drop to before the login (`UsePrivilegeSeparation no`, as in the package's own configuration).
- **Logins by key only.** `setup.sh` puts `PasswordAuthentication no` and `PermitRootLogin prohibit-password` at the top of `sshd_config`: the bootstrap's `mobile` account has a well-known default password, and sshd listens on Wi-Fi too. Set your own with `passwd mobile` if you want `sudo`.
- **Three bootstrap packages go** (`shshd`, `libdimentio0`, `libkrw0`): they need a kernel read/write plug-in that a jailbreak brings, and `apt` installs nothing while that dependency is unmet.
- **Sileo and `/cores/jbloader`:** Sileo takes the paths of `rm`, `mkdir`, `chown` from the jailbreak it detects by marker files. With none it runs `/bin/rm`, which iOS does not have; nothing reports the failure, every source stays "Untitled Repo" and nothing installs. `/cores/jbloader` is the marker of palera1n, whose rootless mode on an iPhone 8 is the same layout as this one. Sileo's root commands (a `posix_spawn` with a persona override, under the entitlement `com.apple.private.persona-mgmt`) worked on this kernel without a change.
- **The boot job needs `ProcessType` `Interactive`:** without it sshd answered 56 s after boot, behind every other daemon; with it, after 8 s.
- **The USB link died for good after the cable was out for 21 s** (patch 0222): the driver's transmit queue of 32 frames filled behind the frame in flight, the bus reset on the way back ended that transfer, and a full queue was only ever emptied by a frame going out. The queue is now emptied when the link goes down. Not reproduced on purpose (a suspend from the Mac did not stall the link); the fix follows from the log of the one failure (frames received, none sent) and the code.

Also there now: `tools/jb/oslog.sh OUT.logarchive` copies the phone's unified log over SSH into an archive that `log show --archive` reads on a Mac (before: a TWRP boot).

Not done: tweak injection (ElleKit needs a hook into launchd's spawns that a jailbreak provides), and a typing path for the bench tools (Sileo's search was not tried; the test install went through a category list). One of five boots during this work had no network because the Wi-Fi firmware crashed during the handshake (seen before, see the kernel log line "the firmware has crashed"); a reboot cures it.

## Repository layout

| Path | Contents |
| --- | --- |
| `xnu/patches/` | Kernel patches, applied in order on top of xnu-8796 (`0079`+ are the Pixel port) |
| `shim/` | The boot shim (`build-pixel.sh`, `pixel.c`, console, pstore) |
| `tools/mkadt.py`, `tools/mkpayload.py` | Apple Device Tree generator and kernel payload packer |
| `tools/sweetgl/` | `sweetgl.dylib`: Mesa freedreno + libdrm/msm emulation over the kernel GPU driver + the EAGL shim for CoreAnimation (Mesa itself is fetched and built by `mesa-setup.sh`) |
| `tools/sweetmtl/` | The Metal device: a Metal plug-in bundle (`SweetMetal.bundle`), a bridge and runtime in Rust, the metal2vulkan shader translator (fetched by `m2v-fetch.sh`) and a C shim on Mesa's Gallium freedreno driver; test tools, `build-ios.sh`, `push.sh` (install over SSH). Its README has the details |
| `tools/sweet-trace/` | Performance tooling for the tracer in the kernel (see below): `dump-pull.py` fetches traces and screenshots from the phone, `trace.py` / `swipes.py` / `events.py` analyse them, `late.py` / `presents.py` / `cpus.py` / `appcost.py` look at late frames, panel cadence and core placement, `bench/std.txt` is the standard touch script (`cc-today.txt`, `cc-heat.txt`: the Control Center tests) |
| `tools/gpu-shaders/`, `tools/ir3asm/` | Hand-written Adreno compute shaders used by the kernel (frame scaling, self-tests) and their assembler |
| `tools/phonectl.py` | Computer side of the USB link: live kernel log, taps, swipes, keys, screenshots, restart into the boot loader |
| `tools/jb/` | SSH and Sileo: `stage.py` (downloads and checks the Procursus bootstrap, builds the first-stage installer archive), `install.sh` and `setup.sh` (the rest, over SSH), `rc.sailfish` (run at every boot), `oslog.sh` (the unified log over SSH) |
| `tools/mkiosroot*.sh`, `tools/sweet-root-tweaks.py` | iOS root image builder and the userland changes it needs |

## Notable kernel pieces

- `bsd/dev/sweet_gpu.c`, `iokit/Kernel/arm/SweetGPU.cpp`: Adreno 530 bring-up and a msm-style buffer/submit interface for user space. A hang (a fence that stands still for 2 s) is recovered: bus halt, soft reset, command processor and zap shader restarted, the hung submits' fences written as done (patch 0224).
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

`trace.py` prints frames per second while animating, CPU time per frame for each thread, which thread a late frame waited for, and call trees (`--root SYMBOL` cuts them at one function; `dsc-syms.py` makes the symbol table of the shared cache). `late.py` counts the frames that reached the panel later than one refresh after the last and says what was going on in each (the finger down, a gesture starting, an animation running; redraws that nobody was working on are left out), `presents.py` gives the cadence of what reaches the panel, `cpus.py` which core each busy thread ran on, `appcost.py` one thread's CPU time per frame on the fast core and off it, `sheet.py` a contact sheet of `phonectl.py shot` screenshots. Wait a few minutes after boot before measuring: iOS's first-boot work keeps the cores busy and the SoC hot.

What 0203 found and removed, per frame of a home screen swipe: about 15 GPU submits, each of which made the kernel flush every page of every buffer it listed (the pmap never clears the modified bit of wired mappings; a third of the render thread), a software SHA-256 signature on every Mach message, and a kernel call that always fails for every image CoreAnimation binds. `sweetgl.dylib` now flushes before a framebuffer-fetch draw only when that draw overlaps pixels drawn since the last flush (`SWEETGL_FBTRACK=0` turns that off) and answers the image call itself (`SWEETGL_WRAP=1` passes it on). `mesa.patch` lets freedreno merge render passes into one kernel submit although their buffers are shared ones, up to 6 command buffers at a time: about 4 submits per frame are left. (Merging a whole frame into one submit is slower: the GPU then starts only when the CPU is done, and the frame waits for it.)

### Control Center and the Today view (patch 0219)

`bench/cc-today.txt` pulls Control Center up five times with a flick and twice slowly with the finger down, then opens the Today view (the widget page left of the first home page) four times. `late.py` on its traces, frames that reached the panel one refresh after the last:

| | before 0219 | with 0219 |
| --- | --- | --- |
| Control Center (about 920 frames) | 59 % | 96 % (three runs: 96.0, 96.1, 96.4) |
| Today view (about 550 frames) | 53 % | 91–94 % |
| Settings scrolling (`bench/std.txt`, about 970 frames) | 95 % | 98 % |
| Home screen page swipes (`bench/std.txt`, about 415 frames) | 96 % | 95 % |

What the traces showed, and what was changed:

- **The GL driver ran on CoreAnimation's render thread.** While Control Center animates in, a frame is about 125 draws into 20 framebuffers with 13 framebuffer-fetch barriers: 28–33 ms of CPU on that one thread (30 frames/s), over half of it in freedreno's draw path, its batch flushes and the kernel submits, with the GPU 17 % busy. Mesa's threaded context, which runs the driver on a thread of its own, is only switched on for a6xx. `mesa.patch` switches it on for a5xx and fixes what that needs: uniforms go in as real buffers, and the fence a batch gets when it is made (pre-a6xx only) is released when a flush replaces it, or each finished batch stays alive and the 32 batch slots are gone after 32 frames. Over the test's frames the render thread now needs 8 ms (median; 13 ms in one of ten) and the driver thread 7 ms.
- **The frame's end waited for the driver thread and the GPU.** `sgl_Flush` was a `glFinish`. Now the display thread queues the flush and returns; the frame has a number that the kernel hears twice (flushed, and from the driver thread: submitted), and the presenter shows a swap only when the frame flushed before it has been submitted (`SWEETGL_ASYNC=0`: as before; older kernels: as before). "Submitted" has to include the submits freedreno parks in user space to merge them with later ones: a flush alone leaves them there (only waiting for a fence sends them), and the presenter then scales a surface without the frame's last draws. The first version did exactly that for nearly every frame, visible as flicker in every animation; the driver thread now sends them before it reports the frame. A swap that arrives while the presenter waits replaces the one it waited for, because backboardd is by then drawing into that surface again.
- **The EAGL shim asked Mesa for state on every draw** (current program, viewport, scissor, the vertex array, a matrix, the framebuffer's texture: about 15 `glGet` calls, 10 % of the render thread). It now keeps what CoreAnimation set.
- **The scheduler placed threads as if all cores were equal.** SpringBoard's main thread ran two thirds of its time on the slow cores while a fast one idled. `choose_processor` now gives the main thread of a foreground app first call on CPU 2, lets the driver thread use it otherwise, and keeps threads the main thread cannot preempt (kernel threads: the presenter, the USB and Bluetooth polls) off it.
- **The clocks.** The touch boost is on by default at 2150 / 1594 MHz, and a button press starts it too (the animation after Home ran at the idle clocks until the governor's next frame-rate reading). At these clocks one busy core heats its sensor by 10 °C and more in half a second, faster than the governor looked: one run went 87, 95, 103 °C in consecutive readings, over the hard limit, and spent the next 20 s at 576–1036 MHz. While a boost is on the sensors are now read every 100 ms, and the boost ends at a ceiling of its own (`sweettherm_up`, or 5 °C below the hard limit if that is lower) after a step at 1824 / 1478 MHz.
- Smaller: every batch flush queued a job for Mesa's trace thread although tracing was off; freedreno read the GPU's fence counter through a stale cache line, so its buffer cache missed and every batch asked the kernel for new ring buffers; the Wi-Fi driver polled a transmit in 10 µs steps for up to 3 s of wall time, and did so for every frame once the chip's firmware had crashed (a quarter of a core in one run).

Two faults that were not about frames turned up in the boots of this work:

- **A PMIC register read as 0 now and then (patch 0221).** The key poll (every 20 ms) sent its command to the PMIC arbiter without the lock every other PMIC access takes; a command that overlapped it was dropped or came back "done" with 0. In 8 of 27 boots that hit one of the six reads that identify the CPU rail's regulator at start, and in 6 of them the kernel then took the rail for unknown and ran the whole session with the fast cores at 883 MHz when idle and the memory fabric at 300 MHz instead of 1363 and 1190; 18 of the 27 logged a failed PMIC read somewhere. Linux holds one lock around every arbiter command; so do we now (no failed or wrong read in the 6 boots since).
- **The restart into the boot loader sometimes ended with the phone off (patch 0220).** It was a warm reset with the reason in a memory cookie. Android on this phone does it differently, as its device tree says (`qcom,store-hard-reset-reason`): a hard reset of the PM8994 with the PMI8994 set to shut down, and the reason in a PM8994 register that the boot loader reads after the cold start. The kernel now does the same (`sweetwarmreset=1`: as before). All 10 restarts since came back; the old way failed once in the 24 before, and about three times in ten in daily use.

### What still misses 60 frames/s

In the Control Center test 4 % of the frames are late, in the Today view test 6–9 %. `late.py` and the call trees say where they are; none of them waits for the GPU or for our render path. They are app-side work in Apple's code, one thread's, on the fastest core at its highest clock:

- **While the finger drags Control Center** (8–12 % of these frames late), SpringBoard's main thread runs ControlCenterUI's layout for every touch position: 15.3 ms of CPU a frame on average and 18.2 ms in one of ten, on CPU 2 at 2150 MHz (23 ms at the idle clocks), 98 % of it in user space (Objective-C dispatch, UIKit, CoreFoundation, CoreAnimation's commit). A frame is 16.7 ms. Touch positions already arrive only 60 times a second, the thread already has the fast core to itself, and this SoC has no higher clock.
- **When a pull begins**, ControlCenterUI builds its status bar and module views on the main thread (`-[CCUIHeaderPocketView setMode:]`, `-[CCUIStatusBar initWithFrame:]`): 65–105 ms of CPU in one piece before the first frame of the gesture. A delay, not a stutter; nothing on the render side can shorten it.
- **When the finger lifts in the Today view**, the main thread ends the gesture and sets up the animation that settles the page (`-[SBHomeScreenOverlayController setPresentationProgress:fromLeading:interactive:animated:completionHandler:]`, then the commit): 23–29 ms in one frame, so one or two frames are missed at that moment, and a few more while the widgets appear (a third of the main thread's time in this test is `-[UIViewController _setViewAppearState:isAnimating:]`). With the finger down it needs 13–17 ms a frame here too.
- **Home screen page swipes** were at 96 % before and are at 95 %: the render thread needs 5 ms a frame there (12 ms before), and the late frames are the main thread's again (10 % of the frames with the finger down, as before).
- **Heat.** `bench/cc-heat.txt` pulls Control Center up and closes it every 2.5 s for two and a half minutes, starting from a phone that is already warm (65–70 °C). Swaps less than 20 ms after the last, per 25 s: 96, 86, 68, 58, 55, 55 %. After half a minute the SoC is at 95 °C (`sweettherm_up=950`; the default is 85 °C), the boost is over and the thermal steps hold that temperature with the clocks at 883–1036 MHz. The frame needs two cores' worth of work at the top clocks (main thread 15 ms, render thread 8 ms, driver thread 7 ms, presenter 3 ms per 16.7 ms), and a phone without a fan cannot give that for long.

## Credits

- [dipa-studio/ios-sweet](https://github.com/dipa-studio/ios-sweet): the original XNU-on-Qualcomm port this builds on.
- [Mesa](https://mesa3d.org/) / freedreno: the open-source Adreno driver that renders iOS here.
- [SourceQuality/ios-taimen](https://github.com/SourceQuality/ios-taimen): `tools/sweetmtl` (the Metal runtime on Gallium, the kernel's GPU hang recovery) and many of the patches named above; its Metal frontend and bridge come from dipa-studio's ios-flame (MIT).
- [steelbrain/metal2vulkan](https://github.com/steelbrain/metal2vulkan): the Metal shader translator (fetched at build time, not copied here).
- [MakrSas/ios-topaz](https://github.com/MakrSas/ios-topaz): the IOAcceleratorES and IOKit-quiesce findings behind the faster boot.
- Apple's open-source XNU, and [blacktop/darwin-xnu-build](https://github.com/blacktop/darwin-xnu-build) for building it.

iOS itself is Apple's and is not distributed here: you build the root from Apple's own IPSW.
