# Roadmap

What other XNU-on-Android ports have working that this port does not, and where each one is documented.
Compiled 2026-12-12 from the ports' own READMEs, notes and commit messages (the ios-sweet and ios-sailfish
fork trees, and hakios). These are their claims; none has been reproduced here yet.

Already working here, for reference: GPU (GLES on the Adreno 530, 56-58 fps), display, touch, buttons, battery
and charging, brightness and display sleep, Wi-Fi (WPA2-PSK), Bluetooth pairing, haptics, thermal governor,
TCC grants (Photos, Music, Podcasts and Health open; xnu 0204),
Location Services with Wi-Fi positioning, Metal for Maps (xnu 0223, 0224, `tools/sweetmtl`), USB Ethernet with the live kernel log and remote control
(xnu 0206 and 0208, `tools/phonectl.py`).

## Priority order

Cheapest and most useful first.

1. ~~**Sandbox extensions for TCC** (Photos, Music, Podcasts, Health)~~ done in xnu 0204
2. ~~**Location Services on**~~ done (Wi-Fi positioning; needs `sailfishbt=1`)
3. ~~**Bluetooth audio (A2DP)**~~ plays (2026-12-17; Wi-Fi coexistence in xnu 0228)
4. ~~**Speaker**~~ done in xnu 0209; **microphones** open
5. **Sensors** (rotation, compass, motion)
6. **Metal**: ~~Maps~~ draws (xnu 0223, 0224, `tools/sweetmtl`), ~~Core Image~~ (Spotify) runs; Weather's effects, Photos and the rest open

Then, as wanted: Weather data and App Store browsing (sapd), video and HEIC decode, flashlight,
keychain storage, Wi-Fi improvements, camera, cellular.

Done out of order, because it shortens every test: ~~USB networking and logs over USB~~ (xnu 0206, 0208),
~~SSH and Sileo~~ (`tools/jb`).

## Items

### 1. Sandbox extensions for TCC (done, xnu 0204)

- **Was:** assetsd aborted with "assetsd requires TCCPhotosService access" and Music died at launch (SIGSEGV),
  both confirmed on this phone with kernel 0203.
- **Cause:** tccd attaches a sandbox extension to every grant. The sandbox policy refused op 5 (extension issue)
  and op 6 (consume) with `ENOENT`, so tccd's preflight answered "denied".
- **Fix:** `xnu/patches/0204-sweet-sandbox-extensions.patch`, after ios-taimen xnu 0313: op 5 issues a token
  (class and path, `;`-separated), op 6 accepts any consume and returns a fresh handle.
- **Result (2026-12-12):** Music, Photos, Podcasts and Health open to their welcome screens; assetsd and Music
  no longer crash.
- **Source:** SourceQuality/ios-taimen `NOTES-taimen.md`, boots 142-148 (2026-10-25).

### 2. Location Services (done)

- **Switch:** locationd reads `LocationServicesEnabledIn8.0` from **mobile's** `com.apple.locationd` preferences,
  not root's. `tools/sweet-root-tweaks.py` sets it on a new root. On an installed root: copy
  `/private/var/mobile/Library/Preferences/com.apple.locationd.plist` out with `tools/hfsread.py`, add the key,
  and put it back with the boot-time installer (`tools/mkinstall.py --file`, mkboot `INSTALL=`). (fairplayd.H2 is
  already removed by `tools/sweet-root-tweaks.py`, which is what unblocked locationd on ios-umi.)
- **Result (2026-12-12):** Weather and Maps show "Allow ... to use your location?"; after allowing, Weather names
  the city for My Location. The position comes from Wi-Fi positioning (locationd's scan, then Apple's server over
  `en0`); there is no GPS driver.
- **Needs Bluetooth up (`sailfishbt=1`).** Without it bluetoothd crash-loops ("Bluetooth fatal error", 20-30
  launches in 4 minutes) and locationd's shared worker queue blocks in MobileBluetooth's attach
  (`_MBTAsyncAttach`, a synchronous XPC to bluetoothd). Location requests are then accepted but never reach the
  Wi-Fi provider, and locationd ends itself every ~4 minutes ("Heartbeat underflow; going to crash now!").
- **Needs a reliable Wi-Fi join:** xnu 0205 (a scanned network's channel from the beacon's DS Parameter Set, not
  the channel the frame was received on; before, 2 of 4 boots tried to join one channel off and failed).
- **Still open:**
  - Settings > Privacy & Security has no Location Services row. ios-umi found the cause: the page asks
    CoreTelephony (`getSubscriptionInfoWithError:`) first, which fails without CommCenter; putting
    `com.apple.CommCenter-noncellular` back into `launchd.plist` brought the row back there (CommCenter then
    crash-loops but answers). qcom-toolbox/ios-umi `NOTES.md` 2026-11-01.
  - Weather has no forecast (needs sapd, below); Maps does not draw its map (needs Metal, item 6).
- **Sources:** ios-taimen `tools/taimen/mkrootfix.py --locationd` and `NOTES-taimen.md` boots 190-193;
  qcom-toolbox/ios-umi `NOTES.md` 2026-10-31.

### 3. Bluetooth audio (A2DP) (plays, 2026-12-17)

- **Result:** on xnu 0227 a paired Sony SRS-XG300 played a test tone from Safari with no mediaserverd abort: the
  "Hawking" stand-in device (`tools/sweetaudio`, since xnu 0201/0209) is what ios-sweet's fix below provides. The
  stream is AAC, 447 ACL packets / 316 KB every 10 s (the right rate for 256 kbit/s). It stuttered while Wi-Fi was
  on and played clean with Wi-Fi off. **Cause:** our Wi-Fi driver kept 802.11 power save off; on the shared-antenna
  QCA6174 the Wi-Fi firmware then cannot ask the AP to hold frames while Bluetooth has the radio. **Fix:** xnu 0228,
  station power save once connected (ath10k's parameters). A/B on one connection with `sysctl kern.sailfish_wlanps`:
  on clean, off choppy (by ear, user).
- **Still open:** `SAILFISH BT: rx resync` about once a second while streaming (the 0202 receive-path recovery,
  `snap 8 < taken 16` every time: the stale event of an 8-byte Number-of-Completed-Packets event raced with the next
  one; no audible effect seen); bluetoothd's one "Bluetooth fatal error ... reason=1201" before the kernel control is
  registered at boot (it restarts and works); AVRCP, HFP and the microphone over Bluetooth not tried.
- **Was:** the speaker connected and stayed connected (xnu 0202), but there was no sound and mediaserverd
  aborted on playback.
- **Likely fix:** tlnlyb2/ios-sweet (also angelo-lign/ios-sweet), commit "Bluetooth audio plays: SweetCodec
  'Hawking' device, btd at 3.2 Mbaud": VirtualAudio built the AP -> A2DP route but dropped it, because every route
  of the default virtual audio device needs a mandatory codec device. A stand-in codec device fixed it. Their
  "Skywalk privileges by entitlement" commit is the part we already did in 0202.
- **Other ports with A2DP:** Yofuness/ios-sunfish (A2DP AAC + AVRCP + HFP), aTechGeekDev/ios-apollo (A2DP, HFP,
  AVRCP; UART at 921600 because 115200 stuttered).

### 4. Speaker (done, xnu 0209) and microphones

- **Result (2026-12-13):** iOS's sounds play through the speaker (confirmed by ear). The path: `SweetAudio.driver`
  in mediaserverd writes to `/dev/sweet-audio`; the kernel (`iokit/Kernel/arm/SailfishAudio.cpp`, from ios-taimen
  0317-0330) feeds an ASM stream on the ADSP, which plays it on quaternary MI2S (pins 58-61) into the TFA9891
  (I2C 0x34 on BLSP2 QUP1, `bsd/dev/sailfish_tfa9891.c`).
- **Differences from ios-taimen (MSM8998):**
  - APR rides **SMD** here, not GLINK: edge 1, channel `apr_audio_svc`, doorbell APCS IPC bit 8. The ADSP
    acknowledged a GLINK open of that name and never answered on it. No QRTR or pd-mapper is needed.
  - The LPASS SMMU (0x1600000): stream 1 goes through context bank 1 with translation off. Writing sTLBGSYNC
    (GR0 0x70) afterwards reset the phone; it is left out.
  - The TFA9891 runs without its own DSP (as mainline `tfa989x.c`): no speaker protection, so the samples are
    capped 20 dB under full scale (`sailfishaudiobelow`).
- **Firmware:** `research/roadmap/pull-audio-fw.sh` reads `adsp.*` from the modem partition in TWRP; the boot-time
  installer (`tools/mkinstall.py --dir`) puts it in `/usr/standalone/firmware/sailfish-audio/` once.
- **Still open:** microphones (ios-taimen: WCD codec over SLIMbus, `docs/taimen-mic-plan.md`), earpiece, headphone
  jack, a louder safe level (needs the amplifier's own DSP and its container file), sound for video.

### 5. Sensors

- **Reference:** ios-taimen reads accelerometer, gyroscope, magnetometer, barometer, ambient light and proximity
  from the SLPI sensor hub over QMI. The screen rotates, Compass works, and CoreMotion gets device motion from a
  sensor fusion in the kernel. Details: `NOTES-taimen.md` boots 175-199 (synthetic gyro 0339 for locationd's
  orientation detector, `CLCompass7` heading in 0350, locationd's `motionCaps` bits).
- ios-umi has ambient light only (SLPI over QRTR/SEE).

### 6. Metal (Maps draws; xnu 0223 to 0226, `tools/sweetmtl`)

- **What there is (2026-12-14):** ios-taimen's SweetMetal (`tools/sweetmtl`) on the Adreno 530. It translates Metal
  shaders with metal2vulkan and runs them on Mesa's Gallium freedreno driver, through the same SweetGPU user client
  sweetgl uses; there is no Vulkan driver. Apps named in `/private/var/sweetmtl/clients` get the device; backboardd
  and SpringBoard stay on GLES.
- **Result:** Maps draws its map (labels, points of interest, the location dot), its controls and the search card,
  pans, and shows Look Around; no Metal refusal and no GPU hang in the runs so far. The test tools pass as on the Adreno 540
  (`tools/sweetmtl/README.md` has the numbers).
- **Core Image (2026-12-17):** Spotify crashed at launch: Core Image fell back to OpenGL, which apps do not have,
  and with a Metal device it asked for something the device did not implement. iOS 16's Core Image builds each of its
  programs with Metal function stitching (a graph of `[[stitchable]]` functions, private API). SweetMetal now writes
  such a graph as a shader module of its own that calls the functions, and the translator links them in. Spotify
  draws right and plays (the user); it feels laggy, which is the UI's CPU load (backboardd 58 %, Spotify 43 %), not
  Metal. `tools/sweetmtl/README.md` "Core Image: function stitching" has the details and `stitchcheck`, a Mac check.
- **What it took here:**
  - xnu 0223: boot-arg `sweetmtl=1` names the plug-in bundle on the `IOAcceleratorES` (ios-taimen 0329).
  - xnu 0224: GPU hang recovery (ios-taimen 0332 and its follow-ups). A deliberate hang (`sweetgpuhang=90`) was
    recovered in 4 ms and the kernel's GPU self-test passed after it. Before, a hang turned the GPU off until reboot.
  - Mesa: compute shaders are limited to 256 vec4 of constants on a5xx. With 268 a kernel wrote outside its image
    on the Adreno 530 (found with `mtlabitest`).
  - sweetgl sets `CA_DISABLE_DETACHED=1` in backboardd. Without it CoreAnimation hands Maps's drawable to the display
    as a layer of its own, and the kernel copies a swap's layers over each other without blending: the panel showed
    the search card and the location dot without the map.
- **Open:**
  - Only Maps and Spotify have run on it; Maps with Look Around included (the street imagery in its panel at 710x534, the
    coverage lines on the map; no refusal, no GPU hang or SMMU fault). Weather opened without asking for a device
    (no forecast data, so no animated background). Safari's WebGL and the poster extensions are not tried.
  - **Photos as a client draws an empty grid**, so it is not on the client lists (without a device it uses its
    other renderer and shows the library as before). What was found and fixed on the way (2026-12-14):
    - It aborted at launch: PhotosUICore reads the largest texture size from Metal's private limits table, which
      the device left at zero. The frontend now fills the table from the answers it already gives.
    - With pictures in the library its first vertex shader, which follows 64-bit pointers into its buffers,
      aborted Mesa's compiler. Mesa 26.3.0 wants such pointers as an address and a 32-bit offset; the shim now
      converts them as Turnip does, and ir3 for a5xx got pointer loads (`m0/mesa-a5xx-ir3.patch`). The shaders
      compile now; **no draw has run one yet**, so the new loads are untested on the GPU.
    - What its draws still need: the runtime refuses them ("MissingDeviceAddress") until it uploads the
      translator's root table of buffer addresses and fills the push-constant field that points at it, and keeps
      those buffers in the GPU submit so the kernel flushes them; and textures over two-plane '420f' surfaces
      (its thumbnails) are "not yet" in the frontend.
  - **Frame rate.** Maps pans at 32 frames/s with the phone cool and 21 to 29 hot, where it was 12 to 14 hot
    (2026-12-14; a scripted pan, `tools/sweetmtl/README.md` "Frame rate on the Pixel 1" has the numbers and how to
    measure). Done: the draws' binding moved off Maps's main thread and cached between frames, the helper threads at
    the caller's priority, less rebinding in the replay, xnu 0225 (the GPU's busy time by process in the kernel's
    log) and 0226 (waits for the GPU no longer wake a thread every 0.1 ms). What limits it now:
    - The GPU: 28 ms for a Maps frame at 400 MHz, nearly all of it fill (4 samples written to memory; tiles are
      slower here and hung the GPU). `SG_MAX_SAMPLES=1` in `/private/var/sweetmtl/env` renders without
      multisampling for 18 ms, with stair-stepped polygon edges; off by default.
    - Heat: a minute of panning takes the phone to thermal level 1 to 2 (CPUs 806 to 1189 MHz, GPU 400 MHz). With
      the location dot visible and nothing moving, Maps still redraws 8 times a second for it and backboardd
      composites the dot's animation.
    - The replay on the queue's thread (6 to 8 ms a frame, which Maps's main thread waits for).
  - ios-taimen's GX power-cycle fallback for a hang the soft reset cannot clear (0372) is not ported: it is written
    for the MSM8998's clock controller.
  - The kernel could blend a swap's layers itself, which would let CoreAnimation detach Maps's drawable again and
    save backboardd a full-screen copy per frame. Not measured.
  - `mtlabitest`: the 4x depth/stencil resolve fails as on the Adreno 540, and a sampled sRGB texture is up to about
    2/4095 off in the four values printed.
- **Reference:** SourceQuality/ios-taimen `tools/sweetmtl`, `docs/taimen-metal-plan.md`, `NOTES-taimen.md` boots
  164-270. Others: ios-umi (Turnip, Adreno 650), hakios (its own driver, "Arcturus").

### Fingerprint sensor as a home button (not possible with a plain driver)

- **Checked 2026-12-13:** the FPC sensor's SPI pins are GPIO 81-84 (BLSP5), and TrustZone owns them: reading
  the TLMM register of gpio81 from the kernel resets the phone. All other pins from 62 to 149 read fine.
  (For the same reason, never read `/sys/kernel/debug/gpio` in TWRP: the dump touches every pin and resets.)
- The interrupt pin (GPIO 86) reads high and stays high: the sensor raises it after reset and only an SPI
  command clears it or arms finger detection.
- **Only route left:** load Android's fingerprint trusted app into QSEE and speak its protocol. Not attempted.

### Weather data and App Store browsing (sapd)

- **Cause:** Apple requires an `X-Apple-ActionSignature` header on App Store storefront and catalog requests,
  Weather's forecasts and WeatherKit's token. It comes from FairPlay SAP ("Mescal"), which fails here
  (`AMSFairPlayGetHardwareInfo -42184`, `SAPInit -42605`).
- **Fix:** oosexgang/hakios-xnu-kernel `tools/sapd/README.md`. sapd is an HTTP signer on `127.0.0.1:8099`,
  built on ipatool v2.7.0's SAP engine, which runs the x86-64 CoreFP from an OS X 10.9 update inside the Unicorn
  emulator. `components/apple-id/src/inject_mescal.m` replaces `-[AMSMescalSession signData:bag:error:]`,
  `+[AMSMescal signaturePromiseFromData:type:bag:]` and `-[AMSMescalFairPlay signData:error:]` in the App Store,
  its daemons, the media apps, Weather and WeatherKit's token service. For the App Store also: `inject_store.c`
  (answers `-[ACAccount ams_storefront]`), `inject_mad.c` (mobileactivationd reports "Activated"), and a
  fairplayd.H2 stand-in so FairPlay calls fail fast.
- **Result there:** the App Store opens on Today; Weather shows the forecast. No sign-in, purchases or downloads.
- **Needed here:** build sapd ourselves (no binary may be published: it contains Apple's code; ~45 MB); the
  `dynamic-codesigning` entitlement for the emulator (check our AMFI); a way to inject the dylibs (hakios uses
  `kern.exec_inject`); check the hooked methods on 16.7.16 (hakios is on 16.5/26/27).
- Related: SuperProgramer64/HackiCloud does iCloud sign-in in Settings by signing on the owner's Mac over USB
  (hakios Poco X6 Pro only).

### Video and HEIC decode (done in software: xnu 0210-0215, sweetgl)

- **HEIC was:** every image opened with the right size and decoded to zeroes (ImageIO -> CMPhoto ->
  VideoToolbox's software HEVC decoder, in the app or in mediaserverd). Five IOSurface defects, found with a
  probe library in SpringBoard that decodes the stock wallpaper layers (`research/roadmap/heic/`):
  - 0210 (ios-umi 0299, 0300): the limits call answered 0 maxima, and planes reported 0 bytes per row
    (CoreVideo refused every planar buffer). After it 2 of 6 test images decoded.
  - 0211 (ios-umi 0302, 0303): child surfaces share the parent's memory; the use-count traps keep the count
    `IOSurfaceIsInUse` reads (pooled tile buffers were reused while in use: pixels changed between decodes).
  - 0212: planes report `IOSurfacePlaneExtendedPixelsOn...` (not needed by this path in the end, but real).
  - 0213 (from ios-umi 0086): `IOSurfaceSetValue` / `CopyValue` / `RemoveValue` and bulk attachments are
    kept. They were ignored, so mediaserverd never saw the padding of the buffer it decodes into ("Pixel buffer
    needs to be at least 864x384, but got 856x376 ... 0/0 edge"). After it all images decoded.
  - 0214 (ios-taimen 0370): planes placed by their creator keep its bytes per row. Rounded up to 64, the last
    luma rows ran into the chroma plane (green tops on narrow images).
- **Result:** 16 of 16 wallpaper HEIC files decode, repeat decodes are identical, and a 4 x 4 grid of colour
  averages matches the same files decoded on a Mac to within 2 levels per channel.
- **Video was:** Safari's players loaded the metadata and ended with media error 3. An exception logger
  inserted into mediaserverd (`research/roadmap/video/exclog.c`) showed why: VideoToolbox's
  `FigGetAlignmentForIOSurfaceOutputToDisplayService` reads `DisplayPipePlaneBaseAlignment` of AppleCLCD as a
  dictionary; ours was a number, and mediaserverd died on `-[__NSCFNumber objectForKey:]` (0215, ios-taimen
  0315). Then the clips played, as solid green: `sweetgl` did not bind two-plane surfaces as textures. Now
  each plane of a `420v`/`420f` surface is its own texture (R8 luma, RG8 chroma), after ios-taimen's eagl.c.
- **Result:** 640x360 H.264 and HEVC test clips (ffmpeg `testsrc2`, served to Safari over the USB link) play
  with the right picture and timecode. Best run: H.264 240 frames in 8.0 s, none dropped; HEVC 180 in 7.8 s.
  With the SoC throttled to 959 MHz and both clips decoding, up to a quarter of the frames were dropped.
- **Open:** no sound (item 4); decode is software only (ios-sunfish's Venus decoder, "vtvenus", would be the
  hardware path); larger videos are not measured; the wallpaper on the phone still uses the PNG twins
  (`tools/wallpaper-heic2png.sh`); 0216 makes the USB screenshot one consistent frame.

### Flashlight

- lopro104/ios-sunfish and aTechGeekDev/ios-apollo: the PMIC flash LED plus the Control Center button.

### SSH / Sileo (done, `tools/jb`, xnu 0222)

- Procursus rootless bootstrap under `/var/jb`, OpenSSH started by launchd (key logins, USB link or Wi-Fi),
  Sileo 2.5.1 installing from the Procursus repository. README, "SSH and Sileo", has the steps and what had to
  be found out. From lopro104/ios-sunfish (`tools/mk-jb.sh`, from HackiOS) and qcom-toolbox/ios-umi
  (`tools/umi-jailbreak-stage.sh`) came the package list and the three packages to remove; the first stage
  through the boot-time installer, the launchd job and Sileo's marker file are this port's.
- **Open:** tweak injection (ElleKit; ios-sunfish loads it from its own init), typing over the USB link.

### USB networking and logs over USB (done, xnu 0206 and 0208)

- **What there is:** boot-arg `sweetusb=2` makes the phone a USB Ethernet adapter (CDC ECM at high speed; NCM
  with `sweetusbncm=1`) with a DHCP server for the computer's end (computer 192.168.7.1, phone 192.168.7.2).
  The kernel log streams over TCP 5141 from the first line; TCP 5144 takes `tap`, `swipe`, `drag`, `key`,
  `shot` and `fastboot`. `tools/phonectl.py` is the computer side. Ported from ios-taimen 0297-0305.
- **Pixel 1 specifics:** the boot loader hands over the DWC3 (0x6a00000) powered and clocked with the QUSB2 PHY
  (0x7411000) up and its PLL locked, so the driver only restarts the device controller. Two things differed
  from the reference: `sys_noc_usb3_axi` (GCC 0x3008) reads 0xaaaaaaaa at hand-over and is switched on by the
  driver, and `rx1_usb2_clkref` is off under Linux too (single-ended reference). A PHY bring-up from the
  device tree's init sequence is in the driver for the case that the PHY is down (not needed so far).
- **Fixed on the way:** endpoints are set up again after a bus reset (macOS sometimes re-enumerates a second
  after the first enumeration; before, the link then stayed "inactive"). Checked with three forced
  re-enumerations from the Mac.
- **Results:** link up 6-10 s after `fastboot boot`; ping 1-5 ms; a 750 x 1334 screenshot in 0.8 s; a test
  boot no longer needs TWRP to fetch its log or to get back to the boot loader.
- **Open:** typing (ios-taimen 0307) and routing iOS's traffic through the computer (0303) are not ported;
  one log client at a time; `tools/sweet-usbnet.sh` (Linux, static address, UDP log) predates the DHCP server.

### Keychain storage

- We have a stub keystore. aTechGeekDev/ios-apollo xnu 0134 (keychain wrap/unwrap), qcom-toolbox/ios-umi 0288/0289
  (wrap key bound to the phone, from socinfo; 0288 panicked, 0289 works), xNekom/ios-mondrian (class keys).

### Wi-Fi improvements

- Ours is WPA2-PSK only, 5 GHz scanned passively. ios-umi: open + WPA2, 2.4 and 5 GHz, ~270 Mbit/s down at 5 GHz.

### Camera

- GiaSen/Bergamota: front and back cameras, viewfinder, zoom, video recording. coreycusick/ios-guacamole: a
  synthetic sensor (AppleCamera IOService) for live preview and photos.

### Cellular

- ios-umi: Snapdragon X55, SIM, LTE registration and data. tosasitill/ios_plj110: SMS and IMS work.

## Not working on any port

Fingerprint / Touch ID, Face ID and the Secure Enclave, NFC, GPS, App Store sign-in and downloads.
