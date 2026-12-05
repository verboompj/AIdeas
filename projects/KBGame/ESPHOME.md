# Oranje Zwart KBGame ESPHome configuration

Copy the first YAML block to `kbgame.yaml` and the second to `secrets.yaml`, in the same directory. Replace the secret placeholders before flashing. This Markdown file itself is not an ESPHome input file.

**Hardware:** Seeed Studio XIAO ESP32S3, SSD1306 128x64 I2C OLED at `0x3C`, and two normally-open buttons. Connect the XIAO's external Wi-Fi antenna.

| Connection | XIAO pin / connector |
| --- | --- |
| OLED VCC / GND | 3V3 / GND |
| OLED SDA / SCL | D4 / GPIO5 and D5 / GPIO6 |
| Team A button | D0 / GPIO1 to GND when pressed |
| Team B button | D1 / GPIO2 to GND when pressed |
| Power | USB-C, regulated 5 V |

The YAML uses chip GPIO numbers, not XIAO `D` labels. D4 is GPIO5, not GPIO4. These assignments use exposed XIAO pins and avoid the ESP32-S3 boot-strapping pins; do not reuse the classic ESP32 pin map.

See the [connection schematic](README.md#connection-schematic) for the OLED, both buttons, USB power, and external antenna wiring.

The device always broadcasts **KBGame-Scoreboard**, while also connecting to home Wi-Fi when available. Use ESPHome **2026.11.2 or newer**, matching the tested custom component's web-server API.

The web interface title is **Oranje Zwart KBGame** and Team A defaults to **Oranje Zwart**. Saved team names are preserved after reflashing. See the [build guide's club branding](README.md#light-club-branding) for orange/black case colours and the official logo assets. The custom scoreboard and logo are embedded in flash; no internet assets are fetched during play. The SSD1306 OLED is monochrome: names and scores cannot have different colours, so small names and large scores distinguish them instead.

## `kbgame.yaml`

```yaml
esphome:
  name: kbgame
  friendly_name: Oranje Zwart KBGame
  min_version: 2026.11.2

external_components:
  - source:
      type: git
      url: https://github.com/verboompj/AIdeas
      ref: main
      path: projects/KBGame/components
    components: [kbgame_web]
    refresh: 1h

kbgame_web:

esp32:
  board: seeed_xiao_esp32s3
  flash_size: 8MB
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
  id: oled_bus
  sda: GPIO5
  scl: GPIO6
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
    initial_value: "Oranje Zwart"
    min_length: 1
    max_length: 32
  - platform: template
    id: team_b_name
    name: "Team B name"
    mode: text
    optimistic: true
    restore_value: true
    initial_value: "Team B"
    min_length: 1
    max_length: 32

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
      number: GPIO1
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
      number: GPIO2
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
    id: font_name
    size: 9
  - file: "gfonts://Roboto"
    id: font_score
    size: 16

display:
  - platform: ssd1306_i2c
    i2c_id: oled_bus
    model: "SSD1306 128x64"
    address: 0x3C
    update_interval: 250ms
    lambda: |-
      static std::string previous_names[2];
      static uint32_t scroll_started[2] = {0, 0};
      const uint32_t now = millis();
      int x1, y1, score_width, score_height;
      it.get_text_bounds(0, 0, "99", id(font_score), TextAlign::TOP_LEFT,
                         &x1, &y1, &score_width, &score_height);
      const int name_right = std::max(1, 127 - score_width - 6);

      auto draw_team = [&](int row, const std::string &name, int score) {
        const std::string text = name.empty() ? (row == 0 ? "Team A" : "Team B") : name;
        if (text != previous_names[row]) {
          previous_names[row] = text;
          scroll_started[row] = now;
        }
        int name_x, name_y, name_width, name_height;
        it.get_text_bounds(0, 0, text.c_str(), id(font_name), TextAlign::TOP_LEFT,
                           &name_x, &name_y, &name_width, &name_height);
        int offset = 0;
        if (name_width > name_right) {
          const int overflow = name_width - name_right;
          const uint32_t travel_ms = uint32_t(overflow) * 125;
          const uint32_t phase = uint32_t(now - scroll_started[row]) % (2000 + travel_ms);
          if (phase > 1000)
            offset = std::min(overflow, int((phase - 1000) / 125));
        }
        const int row_y = row * 22;
        it.start_clipping(0, row_y, name_right, row_y + 22);
        it.print(-offset, row_y + 4, id(font_name), text.c_str());
        it.end_clipping();
        it.printf(127, row_y, id(font_score), TextAlign::TOP_RIGHT, "%02d", score);
      };

      draw_team(0, id(team_a_name).state, id(score_a));
      draw_team(1, id(team_b_name).state, id(score_b));
      it.print(0, 48, id(font_small), "Hold both 1s: reset");
```

## `secrets.yaml`

Keep the populated file local and out of version control. Use unique passwords; the AP password must be 8-63 characters.

```yaml
wifi_ssid: "REPLACE_WITH_HOME_SSID"
wifi_password: "REPLACE_WITH_HOME_WIFI_PASSWORD"
ap_password: "REPLACE_WITH_UNIQUE_AP_PASSWORD"
web_username: "scorekeeper"
web_password: "REPLACE_WITH_UNIQUE_WEB_PASSWORD"
ota_password: "REPLACE_WITH_UNIQUE_OTA_PASSWORD"
```

## Validate, build, and flash

### Existing device in ESPHome Builder

1. Use ESPHome Builder **2026.11.2 or newer**. Edit the device configuration and add the `external_components` and `kbgame_web` sections from the first YAML block, plus its `min_version`. Also copy the updated `font` and `display` sections: scores are **16 px**, team names are **9 px**, and the reset hint remains **8 px**. Keep your existing device identity and populated secrets.
2. Keep `web_server` enabled with its authentication and `local: true`. ESPHome fetches this repository's component, page, and logo during compilation; do not upload `preview.html`.
3. Choose **Install → Wirelessly** for an already-running device, using the existing native OTA password. Use USB if OTA is unavailable. Installation reboots the device and clears the current scores.
4. Reopen the device address, such as `http://192.168.5.10/`, `http://kbgame.local/`, or `http://192.168.4.1/` on its AP. The root page now shows the branded scoreboard. The **Standard ESPHome controls** link opens `/?esphome=1`.

The custom component is fetched from the `main` branch, with a one-hour cache refresh. For a deliberately pinned build, replace `ref: main` with a tested commit. Rebuild/reflash to change the webpage; it is not uploaded separately at runtime.

### Command line / first flash

Run these commands from the directory containing the two YAML files, using an installed ESPHome CLI:

```sh
esphome config kbgame.yaml
esphome compile kbgame.yaml
esphome run kbgame.yaml
```

Use USB for the first flash. Initial builds need internet for dependencies, the GitHub component, the Google font, and the standard embedded web assets. After flashing, scoring and both web pages work without internet.

For local component development, replace the git `source` mapping with `type: local` and `path: components`, and copy this project's `components/` and `assets/` folders beside `kbgame.yaml`. Keep the two folders together: the component embeds the supplied club logo at build time.

This is the reference configuration from the [build guide](README.md). The complete XIAO ESP32S3 firmware passed ESPHome **2026.11.2** validation and compilation with placeholder secrets, including the custom component and updated OLED fonts. Its app image is approximately **892 KB**, using 22.7% of the OTA app partition. The real webpage passed seven browser-test groups against an authenticated ESPHome API simulator, including live updates, names, bounds, reset confirmation, failed commands, disconnection/reconnection, themes, and offline assets. The earlier button state machine and OLED scrolling renderer each passed six host-simulated cases. Physical-board and OTA verification still require flashing with your actual secrets.

## Operation

| Feature | Behaviour |
| --- | --- |
| Device Wi-Fi | Join `KBGame-Scoreboard`, open `http://192.168.4.1/` |
| Home Wi-Fi | Open `http://kbgame.local/` or the router-assigned device IP |
| Browser login | Use `web_username` and `web_password` |
| Physical scoring | Release A or B to add one point; holding one does not repeat |
| Physical reset | Hold both continuously for one second; release both before scoring again |
| Short combined press | No reset and no points |
| Web controls | Branded scoreboard, live scores, plus/minus buttons, editable team names, confirmed reset |
| Standard interface | `/?esphome=1`; its reset action remains immediate |
| Score range | 0-99; corrections cannot go below zero |
| OLED layout | Each 9 px team name on the left, with its fixed two-digit 16 px score on the right; reset hint stays 8 px |
| Long OLED names | Scroll left only when the measured text exceeds the name column; pause one second at each end and repeat |
| Power cycle | Scores return to zero; saved team names restore |

Allow at least 10 seconds after editing names before disconnecting power. ESPHome limits names to 32 UTF-8 bytes (32 ASCII characters); the live webpage checks this before submitting. Start with ASCII for the default display font. Short names remain stationary. Each row scrolls independently at approximately eight pixels per second, restarting at the beginning when its team name changes. Names are clipped to their column so they cannot overlap the scores.

The device AP provides no internet access, including when the home connection is active. Its radio follows the home router's channel, so AP clients may briefly reconnect during channel changes. Home and device-AP subnets must not overlap; change the AP subnet if the home LAN already uses `192.168.4.0/24`.

Keep the HTTP interface on trusted local networks without port forwarding. Browser OTA is disabled; native OTA requires its separate password. See the [build guide's acceptance checklist](README.md#7-build-and-acceptance-sequence) for hardware and dual-mode checks.
