#pragma once

#include "esphome/components/web_server_base/web_server_base.h"
#include "esphome/core/component.h"

namespace esphome::kbgame_web {

class KBGameWeb : public Component, public AsyncWebHandler {
 public:
  explicit KBGameWeb(web_server_base::WebServerBase *base) : base_(base) {}
  void setup() override;
  float get_setup_priority() const override { return setup_priority::WIFI; }
  bool canHandle(AsyncWebServerRequest *request) const override;
  void handleRequest(AsyncWebServerRequest *request) override;

  void set_page(const uint8_t *data, size_t size) {
    page_ = data;
    page_size_ = size;
  }
  void set_logo(const uint8_t *data, size_t size) {
    logo_ = data;
    logo_size_ = size;
  }

 protected:
  web_server_base::WebServerBase *base_;
  const uint8_t *page_{nullptr};
  size_t page_size_{0};
  const uint8_t *logo_{nullptr};
  size_t logo_size_{0};
};

}  // namespace esphome::kbgame_web
