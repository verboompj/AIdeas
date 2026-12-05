# KBGame: Oranje Zwart korfball field and Wi-Fi scoreboard

![ZKV Oranje Zwart Zwolle logo](assets/oranje-zwart-logo.jpg)

## Browser preview

Open [preview.html](preview.html) in a browser for an offline, interactive simulation with editable team names, scoring/correction controls, reset confirmation, and the two-button hold gesture. The logo is embedded in the file.

This file is a simulation, not a connection to an ESP32. Scores reset on reload; names are saved in browser storage when available. Use keyboard **A** and **B**, or two fingers on the simulated buttons, to try the one-second reset.

The real device page is [scoreboard.html](components/kbgame_web/scoreboard.html), embedded by the `kbgame_web` ESPHome component. After flashing the configuration in [ESPHOME.md](ESPHOME.md), opening the device's root address shows the orange/black scoreboard with the logo and live device state. Do not open that HTML file directly to control hardware: its API calls must go to the ESP32 that serves it.

## Build concept

A miniature korfball field with two baskets, a small scoreboard display, and two physical scoring buttons. An ESP32 owns the match state and serves a phone-friendly web page over Wi-Fi. It always broadcasts its own SSID and also connects to home Wi-Fi when in range.

| Control | Behaviour |
| --- | --- |
| Press and release Team A | Add one point to A |
| Press and release Team B | Add one point to B |
| Hold both buttons together for one continuous second | Reset both scores; keep team names |
| Release both before one second | Cancel the combined press; do not add points |
| Web page | View scores, add/subtract points, rename teams, reset match |
| Power on | Start at 0–0; restore saved team names |

This is a **build specification and reference configuration**, not a fabricated enclosure or hardware-tested firmware. The selected controller is a Seeed Studio XIAO ESP32S3 with a four-pin OLED; measure the purchased modules before making their mounts.

### Light club branding

Club: **ZKV Oranje Zwart, Zwolle** — [official website](https://oranje-zwart.nl/).

| Element | Treatment |
| --- | --- |
| Enclosure and front control strip | Matte black, with a narrow orange rim or stripe |
| Team A button | Orange cap, black **A +1** lettering |
| Team B button | Black cap, white **B +1** lettering |
| Control-strip logo | White club logo on the black background |
| Field | Keep green playing surface, white lines, and yellow baskets |
| Web interface title | **Oranje Zwart KBGame**; custom orange/black scoreboard with locally embedded logo |
| Default Team A name | **Oranje Zwart**; still editable through the web page |
| Browser name / score colours | Neutral team names, deep-orange scores |

Suggested fabrication colours are deep orange **`#C44E00`**, near-black **`#111111`**, and white **`#FFFFFF`**. The browser preview uses the same deep-orange accent, without pink or yellow accents. These are project colour choices, not verified official club colour specifications. Keep the club's monochrome logo unchanged rather than recolouring it.

Place the white logo at approximately **x = 55, y = 280**, using a **45 mm wide** decal with its original aspect ratio. This leaves the buttons, display, and field clear. Use a small **ORANJE ZWART** wordmark on the front wall if desired; do not add decoration over field markings or reset instructions.

Logo assets downloaded from the official club website:

- [Black logo on white, JPEG, 300 × 300 px](assets/oranje-zwart-logo.jpg) — [original source](https://oranje-zwart.nl/wp-content/uploads/2022/11/OZ-Logo-1.jpg).
- [White logo with transparency, PNG, 175 × 88 px](assets/oranje-zwart-logo-white.png) — [original source](https://oranje-zwart.nl/wp-content/uploads/elementor/thumbs/Logo-OZ-wit-pzgkzduq8w40pbouro88bvuu9ipcarnokm5finpg6o.png).

The supplied raster assets suit previews and small prototype decals; ask the club for a vector or higher-resolution original before final production. Logo rights remain with the club; these assets are not presented as project-owned or freely licensed. Obtain the club's permission for promotional or commercial use.

The OLED remains monochrome. The device webpage embeds the club logo in firmware; it is not fetched from the internet during play or displayed on the OLED. The SSID remains `KBGame-Scoreboard` and the hostname remains `kbgame.local`.

## 1. Start with the field

Use the standard indoor, two-zone korfball field as the reference: **40 × 20 m**, divided into two 20 × 20 m zones. Each basket is centred between the sidelines, one-sixth of the field length from its end line. The top of the real basket is 3.5 m above the floor.

The confirmed overall case footprint is **600 × 300 mm**, including the controls. A **500 × 250 mm** playing surface fits at **1:80 scale**, preserving the real field's 2:1 proportions while leaving a front control strip:

| Feature | Model dimension |
| --- | --- |
| Playing surface | 500 × 250 mm |
| Each zone | 250 × 250 mm |
| Centre line | Across the width, 250 mm from either end |
| Basket position | 83.3 mm from its end line; 125 mm from either sideline |
| Basket top height | 43.75 mm above the playing surface, including the basket |
| Line width | Approximately 0.6 mm; enlarge slightly if needed for fabrication |

Start with the perimeter, centre line, and two baskets. This is a recognisable representation, not a competition-certified miniature; specialist penalty/free-pass markings and players can be added later.

**Field construction:** use a flat printed or laser-cut top, green paint or vinyl, and white painted/vinyl lines. Do not use thick grass that hides the markings or prevents the baskets standing upright. Make baskets yellow and use removable posts so the model can be transported. Slightly oversized posts and baskets are acceptable for strength.

### Enclosure / case

Confirmed outside case dimensions: **600 × 300 × 40 mm** (**60 × 30 × 4 cm**). The buttons and display sit within this footprint; baskets, button caps, and feet may project above or below the case. The field occupies the rear portion; a **40 mm front strip** contains the controls. A shallow base beneath the whole surface hides wiring and electronics.

All following coordinates are in millimetres, measured from the **rear-left corner**, looking down on the model; x runs along the 600 mm length, y towards the front controls:

| Feature | Position |
| --- | --- |
| Field boundary | x = 50–550, y = 10–260 |
| Centre line | x = 300, y = 10–260 |
| Left basket centre | x = 133.3, y = 135 |
| Right basket centre | x = 466.7, y = 135 |
| Front control strip | x = 0–600, y = 260–300 |
| Team A button centre | x = 170, y = 280 |
| OLED window centre | x = 300, y = 280 |
| Team B button centre | x = 430, y = 280 |
| Club logo centre | x = 55, y = 280 |
| USB access | Side wall adjacent to the ESP32 USB connector |

Use an orange button for A and a black button for B, with contrasting lettering. Label the caps **A +1** and **B +1**, with **Hold both 1 s to reset** on the front wall below the display. Keep button bezels within approximately 30 mm diameter so they clear the field and case edge in the 40 mm strip. A and B are scoring identities, not permanently assigned attacking zones: real teams change zones during a match.

#### First case build: sheet-material cut list

For a simple **3 mm sheet-material enclosure**, use a top and bottom covering four butt-jointed walls. The walls sit between the top and bottom, giving a finished 40 mm case height:

| Qty | Part | Nominal cut size |
| --- | --- | --- |
| 1 | Top / playing-surface panel | 600 × 300 × 3 mm |
| 1 | Removable bottom panel | 600 × 300 × 3 mm |
| 2 | Long walls, front and rear | 600 × 34 × 3 mm |
| 2 | End walls, between the long walls | 294 × 34 × 3 mm |

The nominal clear interior is **594 × 294 × 34 mm** before mounting blocks and supports. Measure the actual sheet thickness `t` before cutting: wall height is `40 - 2t`, and end-wall length is `300 - 2t`. Account for cutting kerf separately.

Use plywood or another suitable sheet material for this first case. Dry-fit and square the walls, attach them to the top, and use small internal corner blocks to screw on the removable bottom. A 600 mm-wide, 3 mm top can flex; add internal supports clear of the electronics and wire paths to keep the playing surface flat.

Recommended construction:

1. Use the cut list above for 3 mm sheet construction. Keep at least 30 mm clear internal height after mounting supports.
2. Mount the XIAO on a small carrier/perfboard or printed clip; do not drill the controller PCB. Secure its carrier and the OLED on insulating mounts rather than loose glue. Leave access to the XIAO BOOT/RESET buttons.
3. Drill button holes to the selected buttons' actual mounting diameter. For the proposed 0.96-inch OLED, start with an approximately 24 × 14 mm viewing window, then adjust to the measured active area. Screw its PCB to a bracket underneath.
4. Connect the supplied external Wi-Fi antenna to the XIAO's U.FL connector. Position the antenna at an outer plastic edge, away from metal, wiring bundles, and copper-backed field material; do not cover it with conductive material. Follow Seeed's antenna guidance.
5. Add cable strain relief, four rubber feet, and screw access from below. Keep cables clear of the basket mounting points.

A 600 mm top exceeds many hobby printers' beds. Use cut sheet material or split a printed shell into joined sections. PETG is a practical shell material; PLA is suitable for indoor prototypes but should not be left in a hot car. This design is not weatherproof.

**First physical milestone:** cut and dry-fit the 600 × 300 × 40 mm case, mark the field and control centres, and check fit with the actual buttons, OLED, and ESP32. Do not cut final display/button openings or USB access until the purchased modules are measured. Use temporary baskets and a paper display outline to confirm access before fixing electronics mounts.

## 2. ESP32 components

| Qty | Component | Selection / purpose |
| --- | --- | --- |
| 1 | Seeed Studio XIAO ESP32S3 | 8 MB flash; 21 × 17.8 mm board; USB-C programming and power |
| 1 | XIAO external Wi-Fi antenna | Usually supplied with the board; connect to its U.FL socket |
| 1 | 0.96-inch 128 × 64 I²C OLED | SSD1306, four pins, 3.3 V compatible, usually address `0x3C` |
| 2 | Normally-open momentary pushbuttons | Non-latching, preferably unlit; different colours |
| 1 | USB supply | Regulated 5 V, at least 1 A |
| 1 | USB data cable | Must support programming as well as power |
| 1 set | Hook-up wire, connectors, small perfboard | Prototype with jumpers; secure/solder the finished build |
| 1 set | Standoffs, screws, feet | Insulating mounting and serviceable enclosure |
| 1 set | Field, enclosure, two posts and baskets | Printed, cut, or assembled as described above |

A USB power bank is an optional portable supply. Test that it stays on at this device's relatively low load; some banks shut off automatically. Do not add bare lithium cells or a charger circuit to the first version.

The small OLED is intended for tabletop viewing, not a full-sized sports hall. A larger display is a later hardware/layout change. A 1.3-inch module may use **SH1106**, so do not substitute it without checking the driver and mounting dimensions.

## 3. Wiring scheme

This pin map is for the **Seeed Studio XIAO ESP32S3**, not a classic ESP32 DevKit. The configuration uses chip GPIO numbers; the table also gives the XIAO `D` labels. In particular, **D4 = GPIO5** and **D5 = GPIO6**.

| From | To | Notes |
| --- | --- | --- |
| USB 5 V supply | XIAO USB-C socket | Power through the board's USB input |
| XIAO `3V3` | OLED `VCC` | Keep OLED and I²C pull-ups at 3.3 V |
| XIAO `GND` | OLED `GND` | Common ground |
| XIAO `D4` / `GPIO5` | OLED `SDA` | I²C data |
| XIAO `D5` / `GPIO6` | OLED `SCL` | I²C clock |
| XIAO `D0` / `GPIO1` | Team A button contact 1 | Input with internal pull-up |
| Team A button contact 2 | XIAO `GND` | Press pulls GPIO1 low |
| XIAO `D1` / `GPIO2` | Team B button contact 1 | Input with internal pull-up |
| Team B button contact 2 | XIAO `GND` | Press pulls GPIO2 low |

### Connection schematic

```text
Regulated 5 V USB supply -----> XIAO USB-C socket

Seeed XIAO ESP32S3              SSD1306 I2C OLED (128x64)
  3V3 ------------------------ VCC
  GND ------------------------ GND
  D4 / GPIO5 ----------------- SDA
  D5 / GPIO6 ----------------- SCL

  D0 / GPIO1 ----o / o--------- GND   Team A button (normally open)
  D1 / GPIO2 ----o / o--------- GND   Team B button (normally open)

  U.FL socket ---------------- External Wi-Fi antenna
```

All `GND` connections return to the same XIAO ground. The button symbols show the unpressed state; pressing closes the connection to ground. Both buttons use internal pull-ups enabled in [ESPHOME.md](ESPHOME.md), so no series resistor is needed. Holding both for one second resets the scores.

Both buttons are **active-low**. No external resistor is required for short internal wiring; the configuration enables the internal pull-ups. For longer/noisy wiring, consider a 10 kΩ pull-up to 3.3 V per input and test debounce again.

Most OLED breakout boards include I²C pull-ups. Check the module before adding more; if absent, add approximately 4.7 kΩ from SDA to 3.3 V and from SCL to 3.3 V. Keep the I²C wiring short, preferably below 20 cm.

Do not feed 5 V into an ESP32 GPIO. Do not power simultaneously through USB and an external board power pin unless the board explicitly supports it. For four-leg tactile switches, use contacts that become connected **only when pressed**; two legs on the same side may already be connected.

Before powering: check continuity, check for a short between 3V3 and GND, and verify the OLED's pin order. Module pin orders vary.

## 4. ESPHome configuration

The complete configuration lives only in [ESPHOME.md](ESPHOME.md), with the `kbgame.yaml` block, secrets template, wiring pin map, and validation/flashing instructions.

### Firmware choices

- ESPHome on ESP32 using ESP-IDF.
- No Home Assistant, MQTT broker, cloud service, or internet connection required during play.
- Device name: `kbgame`; always-on SSID: `KBGame-Scoreboard`, with simultaneous home Wi-Fi connectivity when available.
- Scores bounded to 0–99, allowing a readable two-digit display. Web minus buttons correct accidental points.
- Team names support up to 32 UTF-8 bytes (32 ASCII characters). On the OLED, 9 px names stay still when they fit and scroll within their own column otherwise; both 16 px scores remain fixed and visible.
- Scores remain in RAM and intentionally reset after power loss/reboot. Team names persist in flash; allow at least 10 seconds after editing before removing power.
- Single-button points are awarded on **release**, not press. This prevents a reset gesture from first adding a point to each team.
- Once both buttons overlap, scoring is suppressed until both are released. A reset fires once per gesture after one continuous second with both down.

Follow [ESPHOME.md](ESPHOME.md#validate-build-and-flash) for USB flashing or an existing device's wireless update. The firmware and embedded web assets need internet to build, but not during play. The complete configuration has passed ESPHome 2026.11.2 validation/compilation; on-device verification remains a hardware implementation milestone.

## 5. Website hosted on the ESP32

Use the **custom orange/black scoreboard**, served by the small `kbgame_web` external component in this repository. It embeds the HTML, CSS, JavaScript, and official logo in flash and displays neutral team names, deep-orange scores, plus/minus controls, editable names, and a confirmed reset. No CDN, browser storage, or internet connection is needed during play.

ESPHome's built-in version 3 interface remains embedded with `local: true`, available through the **Standard ESPHome controls** link at `/?esphome=1`. The custom page does not replace the scoring logic, GPIO handling, Wi-Fi, or OLED driver.

The ESP32 is the single source of truth. Physical buttons and browser actions update the same score variables; score publications are streamed to connected pages. Reopening the page loads the current state rather than starting a new match. The OLED refreshes within approximately 250 ms.

### Phone workflow

| Device connection | Phone connection | Browser address |
| --- | --- | --- |
| Connected to home Wi-Fi | Same LAN, without client isolation | `http://kbgame.local/`, or the ESP32's router-assigned IP |
| Always-on AP, whether or not home Wi-Fi is available | Join `KBGame-Scoreboard` | `http://192.168.4.1/` |

Enter the web username/password, check the scores, edit either name, or press the appropriate plus/minus button. Resetting from the custom scoreboard requires confirmation. **The reset button on the standard ESPHome page is still immediate and has no undo**; its label makes this explicit.

mDNS names do not work on every phone/network. Use a DHCP reservation in the home router if a predictable home-network IP is needed. Do not hard-code a home IP without knowing the subnet.

Keep this an authenticated **local-only HTTP service**. HTTP is not end-to-end encrypted; use trusted Wi-Fi and unique credentials. Do not port-forward it or expose it to the internet. Native OTA is password-protected; browser OTA is disabled in the reference.

### How the custom page connects

The component handles `/`, `/scoreboard`, and `/kbgame-logo.jpg`, registered before the built-in page through ESPHome's web-server authentication/origin middleware. The root query `?esphome=1` passes through to the standard interface. The HTML is gzip-compressed at build time; the JPEG is also served directly from flash.

The browser subscribes to `/events` for initial state and live physical/web updates. It sends POST requests to ESPHome's existing button and text entities; it never increments independent browser counters. Controls stay disabled until all four score/name states arrive and pause on disconnection. Failed commands are not automatically retried, avoiding duplicate points; check the displayed state before trying again.

This integration targets **ESPHome 2026.11.2 or newer**, using encoded entity names rather than legacy object IDs. Keep the configured entity names in the reference unchanged; the editable team-name values can change freely. Edited values are rendered as text, not HTML. Saving names sends two independent requests, so a connection failure can save one name but not the other; the page reports uncertainty rather than claiming both saved.

## 6. Dual-mode Wi-Fi: always-on SSID plus home connection

The ESP32 operates as an **access point and station simultaneously (AP+STA)**. With `ap_mode: always_on`, it starts `KBGame-Scoreboard` at boot and keeps that SSID available while also trying to join the configured home network. This replaces the original fallback-only design: there is no 30-second wait for home Wi-Fi to fail before starting the AP.

Use an ESPHome release that supports `wifi.ap.ap_mode: always_on`; older versions may reject this option. `post_connect_roaming: false` follows ESPHome's guidance to prevent roaming scans from taking the AP down.

| Situation | Expected behaviour |
| --- | --- |
| Home Wi-Fi available and internet working | Join home Wi-Fi and keep `KBGame-Scoreboard` active; either local connection can access the scoreboard |
| Home Wi-Fi available but internet down | Both Wi-Fi interfaces remain usable; local scoring still works |
| Away from home, router off, or wrong Wi-Fi credentials | `KBGame-Scoreboard` remains available; device continues trying to connect home |
| Phone joins the device AP | Phone gets a local address; scoreboard is at `192.168.4.1` |
| Home Wi-Fi becomes reachable again | Device reconnects while keeping its own SSID active; AP clients may briefly reconnect if the radio channel changes |
| No phone or router connected | Physical buttons and OLED still work; Wi-Fi timeout does not reboot the match |

The device AP supplies **no internet access**, even when the ESP32 is connected to home Wi-Fi. It is not a router, bridge, or Wi-Fi repeater. If the phone warns “No internet”, choose to remain connected. Disable automatic switching away from that SSID if necessary. Open the explicit `http://192.168.4.1/` address in a full browser rather than relying on an automatic captive-portal pop-up.

The ESP32 has one Wi-Fi radio: its AP shares the home router's channel when connected. Channel changes can briefly interrupt AP clients, so “always-on” does not mean uninterrupted connections during network transitions. Refresh the page if needed; scores remain in device RAM. Ensure the home LAN does not also use the AP's `192.168.4.0/24` subnet; if it does, configure the device AP on a different subnet and update the phone address in this guide.

The reference deliberately omits `captive_portal:`. Its Wi-Fi provisioning page can take precedence over the scoreboard while the AP is active, and adds a browser firmware-update surface that this first version does not need. Home credentials are initially supplied through `secrets.yaml`. On current ESPHome releases, the locally embedded web server can provide captive behaviour itself, but manual IP access remains the dependable workflow.

No internet-loss detection is necessary. Routing internet traffic through the device would require a different mode, such as ESPHome's WISP mode, and is outside this scoreboard's scope.

## 7. Build and acceptance sequence

1. **Field and case:** verify scale, post positions, control-strip usability, removable bottom, and actual component fit.
2. **Bench electronics:** wire USB power and OLED first. Confirm I²C detection at `0x3C`; fit the buttons only after the display works.
3. **Firmware:** validate and compile the reference using the selected ESPHome release, then flash over USB. Resolve board/driver differences before enclosure assembly.
4. **Scoring:** test A/B separately, long single presses, brief combined presses, and one-second reset. Ensure release after reset never awards points.
5. **Web control:** compare browser and OLED after physical and web actions. Test both corrections at zero and increments at 99; ensure values stay within 0–99.
6. **Names:** edit both, wait at least 10 s, power-cycle, and confirm names restore while scores return to zero. Confirm short names stay still, long names scroll without covering either score, and supported characters render. Rename a scrolling team and verify its animation starts again from the beginning.
7. **Simultaneous mode:** with home Wi-Fi connected, confirm `KBGame-Scoreboard` is still visible. Use one client on the home LAN and another on the device AP; confirm both see the same scores and can control them. Disconnect the router's WAN while leaving Wi-Fi on; confirm local scoring still works.
8. **AP-only operation:** make home Wi-Fi unreachable, confirm the device SSID remains available, and use `192.168.4.1`. Reboot away from home and confirm the AP starts without waiting for a fallback timeout. Load the page with mobile data disabled to prove no online assets are required.
9. **Reset edge cases:** hold both for several seconds; reset should fire once. Release one and keep the other held; no point should appear. Release and press one again; normal scoring resumes. Interrupt a combined hold before one second, then re-hold both; only a new continuous one-second hold may reset.
10. **Standalone endurance:** leave it powered for more than 20 minutes without a router or phone, then confirm buttons/display work and the match has not rebooted. Restore home Wi-Fi and verify scores survive the network transition, the device SSID stays active, and AP clients can reconnect after any channel change.
11. **Final assembly:** disconnect power, secure boards/wires, close the case, and repeat the physical and dual-mode phone checks.

## References

- [IKF Rules of Korfball 2026](https://korfball.sport/wp-content/uploads/2026/07/The-Rules-of-Korfball-2026.pdf): field dimensions, post positions, and basket height.
- [ESPHome Wi-Fi](https://esphome.io/components/wifi/#always-on-access-point): simultaneous AP/station operation, roaming settings, and channel behaviour.
- [ESPHome Web Server](https://esphome.io/components/web_server/): local embedded assets, authentication, and AP behaviour.
- [ESPHome Template Text](https://esphome.io/components/text/template/): editable/restored team names.
- [ESPHome SSD1306 OLED](https://esphome.io/components/display/ssd1306/): driver, I²C wiring, and rendering.
- [ESPHome Web Server API](https://esphome.io/web-api/): commands and server-sent state events.
- [Seeed XIAO ESP32S3 pinout](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/#hardware-overview): board pin mapping, power, boot pins, and external antenna.
