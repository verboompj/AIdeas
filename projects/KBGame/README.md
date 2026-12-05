# KBGame: tabletop korfball field and Wi-Fi scoreboard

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

This is a **build specification and reference configuration**, not a fabricated enclosure or hardware-tested firmware. Dimensions assume a classic ESP32 DevKit and a four-pin OLED; measure the purchased modules before making their mounting holes.

## 1. Start with the field

Use the standard indoor, two-zone korfball field as the reference: **40 × 20 m**, divided into two 20 × 20 m zones. Each basket is centred between the sidelines, one-sixth of the field length from its end line. The top of the real basket is 3.5 m above the floor.

At **1:100 scale**:

| Feature | Model dimension |
| --- | --- |
| Playing surface | 400 × 200 mm |
| Each zone | 200 × 200 mm |
| Centre line | Across the width, 200 mm from either end |
| Basket position | 66.7 mm from its end line; 100 mm from either sideline |
| Basket top height | 35 mm above the playing surface |
| Line width | Approximately 0.5 mm; enlarge slightly if needed for fabrication |

Start with the perimeter, centre line, and two baskets. This is a recognisable representation, not a competition-certified miniature; specialist penalty/free-pass markings and players can be added later.

**Field construction:** use a flat printed or laser-cut top, green paint or vinyl, and white painted/vinyl lines. Do not use thick grass that hides the markings or prevents the baskets standing upright. Make baskets yellow and use removable posts so the model can be transported. Slightly oversized posts and baskets are acceptable for strength.

### Enclosure / case

Proposed outside dimensions: **440 × 300 × 40 mm**, excluding baskets and button caps. The field occupies the rear portion; an 80 mm front strip contains the controls. A shallow base beneath the whole surface hides wiring and electronics.

All following coordinates are in millimetres, measured from the **rear-left corner**, looking down on the model; x runs along the 440 mm length, y towards the front controls:

| Feature | Position |
| --- | --- |
| Field boundary | x = 20–420, y = 20–220 |
| Centre line | x = 220, y = 20–220 |
| Left basket centre | x = 86.7, y = 120 |
| Right basket centre | x = 353.3, y = 120 |
| Team A button centre | x = 120, y = 260 |
| OLED window centre | x = 220, y = 260 |
| Team B button centre | x = 320, y = 260 |
| USB access | Side wall adjacent to the ESP32 USB connector |

Use contrasting button colours, for example blue for A and red for B. Label them **A +1** and **B +1**, with **Hold both 1 s to reset** between them. A and B are scoring identities, not permanently assigned attacking zones: real teams change zones during a match.

Recommended construction:

1. Make a 3 mm top, 2–3 mm side walls, and a removable 3 mm bottom. Target at least 30 mm clear internal height.
2. Put the ESP32 and OLED on insulating standoffs, secured with screws rather than loose glue. Leave access to the ESP32 BOOT/EN buttons.
3. Drill button holes to the selected buttons' actual mounting diameter. For the proposed 0.96-inch OLED, start with an approximately 24 × 14 mm viewing window, then adjust to the measured active area. Screw its PCB to a bracket underneath.
4. Keep the ESP32 antenna at an outer plastic edge, away from metal, wiring bundles, and copper-backed field material. Follow the selected board's antenna-clearance guidance.
5. Add cable strain relief, four rubber feet, and screw access from below. Keep cables clear of the basket mounting points.

A 440 mm top exceeds many hobby printers' beds. Use laser-cut sheet material or split the printed shell into joined sections. PETG is a practical shell material; PLA is suitable for indoor prototypes but should not be left in a hot car. This design is not weatherproof.

**First physical milestone:** assemble the unpowered field and enclosure with temporary baskets, button blanks, and a paper display outline. Confirm access and fit before committing to electronics mounts.

## 2. ESP32 components

| Qty | Component | Selection / purpose |
| --- | --- | --- |
| 1 | Classic ESP32-WROOM-32 DevKit | 4 MB flash minimum; USB programming and power; reference pin map below |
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

This pin map is for a **classic ESP32 DevKit**, not an ESP32-C3/S3 board. Use GPIO numbers printed on the board, not physical header position.

| From | To | Notes |
| --- | --- | --- |
| USB 5 V supply | ESP32 USB socket | Power through the board's USB input |
| ESP32 `3V3` | OLED `VCC` | Keep OLED and I²C pull-ups at 3.3 V |
| ESP32 `GND` | OLED `GND` | Common ground |
| ESP32 `GPIO21` | OLED `SDA` | I²C data |
| ESP32 `GPIO22` | OLED `SCL` | I²C clock |
| ESP32 `GPIO25` | Team A button contact 1 | Input with internal pull-up |
| Team A button contact 2 | ESP32 `GND` | Press pulls GPIO25 low |
| ESP32 `GPIO26` | Team B button contact 1 | Input with internal pull-up |
| Team B button contact 2 | ESP32 `GND` | Press pulls GPIO26 low |

Both buttons are **active-low**. No external resistor is required for short internal wiring; the configuration enables the internal pull-ups. For longer/noisy wiring, consider a 10 kΩ pull-up to 3.3 V per input and test debounce again.

Most OLED breakout boards include I²C pull-ups. Check the module before adding more; if absent, add approximately 4.7 kΩ from SDA to 3.3 V and from SCL to 3.3 V. Keep the I²C wiring short, preferably below 20 cm.

Do not feed 5 V into an ESP32 GPIO. Do not power simultaneously through USB and an external board power pin unless the board explicitly supports it. For four-leg tactile switches, use contacts that become connected **only when pressed**; two legs on the same side may already be connected.

Before powering: check continuity, check for a short between 3V3 and GND, and verify the OLED's pin order. Module pin orders vary.

## 4. ESPHome configuration

The complete configuration is also available separately in [ESPHOME.md](ESPHOME.md), with a secrets template and flashing instructions.

### Firmware choices

- ESPHome on ESP32 using ESP-IDF.
- No Home Assistant, MQTT broker, cloud service, or internet connection required during play.
- Device name: `kbgame`; always-on SSID: `KBGame-Scoreboard`, with simultaneous home Wi-Fi connectivity when available.
- Scores bounded to 0–99, allowing a readable two-digit display. Web minus buttons correct accidental points.
- Scores remain in RAM and intentionally reset after power loss/reboot. Team names persist in flash; allow at least 10 seconds after editing before removing power.
- Single-button points are awarded on **release**, not press. This prevents a reset gesture from first adding a point to each team.
- Once both buttons overlap, scoring is suppressed until both are released. A reset fires once per gesture after one continuous second with both down.

Copy the following reference block into `kbgame.yaml` when starting the firmware implementation. It includes the web interface; no separate HTML hosting is needed.

```yaml
esphome:
  name: kbgame
  friendly_name: KBGame

esp32:
  board: esp32dev
  framework:
    type: esp-idf

logger:

# No native API is needed for standalone operation.
ota:
  - platform: esphome
    password: !secret ota_password

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  reboot_timeout: 0s
  post_connect_roaming: false
  ap:
    ssid: "KBGame-Scoreboard"
    password: !secret ap_password
    ap_mode: always_on

web_server:
  port: 80
  version: 3
  local: true
  log: false
  ota: false
  auth:
    username: !secret web_username
    password: !secret web_password

preferences:
  flash_write_interval: 10s

i2c:
  sda: GPIO21
  scl: GPIO22
  scan: true
  frequency: 100kHz

globals:
  - id: score_a
    type: int
    restore_value: false
    initial_value: '0'
  - id: score_b
    type: int
    restore_value: false
    initial_value: '0'

text:
  - platform: template
    id: team_a_name
    name: "Team A name"
    mode: text
    optimistic: true
    restore_value: true
    initial_value: "Team A"
    min_length: 1
    max_length: 12
  - platform: template
    id: team_b_name
    name: "Team B name"
    mode: text
    optimistic: true
    restore_value: true
    initial_value: "Team B"
    min_length: 1
    max_length: 12

sensor:
  - platform: template
    id: score_a_sensor
    name: "Team A score"
    accuracy_decimals: 0
    update_interval: 1s
    lambda: return id(score_a);
  - platform: template
    id: score_b_sensor
    name: "Team B score"
    accuracy_decimals: 0
    update_interval: 1s
    lambda: return id(score_b);

script:
  - id: change_score
    mode: queued
    parameters:
      team: int
      delta: int
    then:
      - lambda: |-
          int &score = team == 0 ? id(score_a) : id(score_b);
          score = std::max(0, std::min(99, score + delta));
          id(score_a_sensor).publish_state(id(score_a));
          id(score_b_sensor).publish_state(id(score_b));
  - id: reset_match
    then:
      - lambda: |-
          id(score_a) = 0;
          id(score_b) = 0;
          id(score_a_sensor).publish_state(0);
          id(score_b_sensor).publish_state(0);

button:
  - platform: template
    name: "Team A plus 1"
    on_press:
      - script.execute:
          id: change_score
          team: 0
          delta: 1
  - platform: template
    name: "Team B plus 1"
    on_press:
      - script.execute:
          id: change_score
          team: 1
          delta: 1
  - platform: template
    name: "Team A minus 1"
    on_press:
      - script.execute:
          id: change_score
          team: 0
          delta: -1
  - platform: template
    name: "Team B minus 1"
    on_press:
      - script.execute:
          id: change_score
          team: 1
          delta: -1
  - platform: template
    name: "Reset match - no undo"
    on_press:
      - script.execute: reset_match

binary_sensor:
  - platform: gpio
    id: physical_a
    internal: true
    pin:
      number: GPIO25
      mode:
        input: true
        pullup: true
      inverted: true
    filters:
      - delayed_on_off: 20ms
  - platform: gpio
    id: physical_b
    internal: true
    pin:
      number: GPIO26
      mode:
        input: true
        pullup: true
      inverted: true
    filters:
      - delayed_on_off: 20ms

interval:
  - interval: 20ms
    then:
      - lambda: |-
          if (!id(physical_a).has_state() || !id(physical_b).has_state())
            return;
          static bool previous_a = false;
          static bool previous_b = false;
          static bool chord = false;
          static bool timing = false;
          static bool reset_done = false;
          static uint32_t both_since = 0;
          const bool a = id(physical_a).state;
          const bool b = id(physical_b).state;
          const uint32_t now = millis();

          if (a && b) {
            chord = true;
            if (!timing) {
              timing = true;
              both_since = now;
            }
            if (!reset_done && uint32_t(now - both_since) >= 1000) {
              id(reset_match).execute();
              reset_done = true;
            }
          } else {
            timing = false;
          }

          if (!chord) {
            if (previous_a && !a)
              id(change_score).execute(0, 1);
            if (previous_b && !b)
              id(change_score).execute(1, 1);
          }
          if (!a && !b) {
            chord = false;
            reset_done = false;
          }
          previous_a = a;
          previous_b = b;

font:
  - file: "gfonts://Roboto"
    id: font_small
    size: 8
  - file: "gfonts://Roboto"
    id: font_score
    size: 20

display:
  - platform: ssd1306_i2c
    model: "SSD1306 128x64"
    address: 0x3C
    update_interval: 250ms
    lambda: |-
      it.print(0, 4, id(font_small), id(team_a_name).state.c_str());
      it.printf(127, 0, id(font_score), TextAlign::TOP_RIGHT,
                "%02d", id(score_a));
      it.print(0, 26, id(font_small), id(team_b_name).state.c_str());
      it.printf(127, 22, id(font_score), TextAlign::TOP_RIGHT,
                "%02d", id(score_b));
      it.print(0, 48, id(font_small), "Hold both 1s: reset");
```

Create a local `secrets.yaml` with these keys. **Replace every placeholder before flashing; do not commit the populated secrets file.**

```yaml
wifi_ssid: "REPLACE_WITH_HOME_SSID"
wifi_password: "REPLACE_WITH_HOME_WIFI_PASSWORD"
ap_password: "REPLACE_WITH_UNIQUE_AP_PASSWORD"
web_username: "scorekeeper"
web_password: "REPLACE_WITH_UNIQUE_WEB_PASSWORD"
ota_password: "REPLACE_WITH_UNIQUE_OTA_PASSWORD"
```

Use a unique AP password of 8–63 characters. AP and web authentication are separate: joining the Wi-Fi does not automatically grant control of the scoreboard.

The reference uses short team names and the font's default character set. Start with ASCII names; accented/non-Latin names require appropriate font glyphs and a display-fit check. Web controls remain labelled A/B even after renaming so physical button identities do not become ambiguous.

**Initial setup requires a computer and internet** to obtain ESPHome, build dependencies, the Google font, and embedded web assets. Those assets are compiled into the firmware; the device and phone do not need internet during a match. For reproducible/offline builds, retain a local font and dependency/assets cache. If a Home Assistant API is added later, set its `reboot_timeout: 0s` as well to avoid standalone-operation reboots.

Using an installed ESPHome CLI:

```sh
esphome config kbgame.yaml
esphome compile kbgame.yaml
esphome run kbgame.yaml
```

Use USB for the first flash; identify the correct serial port when prompted. Retain the successful configuration and ESPHome version before trying OTA updates. Firmware compilation and on-device verification remain implementation milestones; this reference has not been validated against an installed ESPHome release or a physical board.

## 5. Website hosted on the ESP32

For version one, use **ESPHome's built-in version 3 web interface**, embedded locally with `local: true`. It provides the required score sensors, action buttons, and editable team-name text entities. It is an entity-control page, not a bespoke graphical korfball app.

The ESP32 is the single source of truth. Physical buttons and browser actions update the same score variables; score publications are streamed to connected pages. Reopening the page loads the current state rather than starting a new match. The OLED refreshes within approximately 250 ms.

### Phone workflow

| Device connection | Phone connection | Browser address |
| --- | --- | --- |
| Connected to home Wi-Fi | Same LAN, without client isolation | `http://kbgame.local/`, or the ESP32's router-assigned IP |
| Always-on AP, whether or not home Wi-Fi is available | Join `KBGame-Scoreboard` | `http://192.168.4.1/` |

Enter the web username/password, check the scores, edit either name, or press the appropriate plus/minus button. **The built-in reset button is immediate and has no undo or confirmation dialog**; its label makes this explicit.

mDNS names do not work on every phone/network. Use a DHCP reservation in the home router if a predictable home-network IP is needed. Do not hard-code a home IP without knowing the subnet.

Keep this an authenticated **local-only HTTP service**. HTTP is not end-to-end encrypted; use trusted Wi-Fi and unique credentials. Do not port-forward it or expose it to the internet. Native OTA is password-protected; browser OTA is disabled in the reference.

### Optional custom website, later

Only add a bespoke scoreboard page if the built-in page proves too cumbersome. It should have large A/B scoring controls, live scores, short editable team names, correction controls, a connection indicator, and a confirmed reset.

A custom page must still be **served from the ESP32 with all assets local**; an external website/CDN would defeat offline use. Arbitrary HTML routes are not provided by ordinary `web_server` YAML: use a maintained ESPHome external component/custom handler or evaluate custom firmware. This is a separate implementation decision, not something the reference silently assumes.

Use the ESPHome REST API for commands and `/events` for live updates; use server state rather than independent browser counters. URL paths depend on the ESPHome release: current documentation uses encoded **entity names**, while older releases used object IDs. Check the flashed version before writing a custom client. Display edited names as text, not HTML.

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
6. **Names:** edit both, wait at least 10 s, power-cycle, and confirm names restore while scores return to zero. Confirm maximum-length names fit and supported characters render.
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
