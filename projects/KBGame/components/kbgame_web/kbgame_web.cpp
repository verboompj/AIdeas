#include "kbgame_web.h"

namespace esphome::kbgame_web {

void KBGameWeb::setup() {
  // Register before web_server (WIFI - 1), retaining its auth/origin middleware.
  this->base_->add_handler(this);
}

bool KBGameWeb::canHandle(AsyncWebServerRequest *request) const {
  if (request->method() != HTTP_GET)
    return false;
  char buffer[AsyncWebServerRequest::URL_BUF_SIZE];
  const auto url = request->url_to(buffer);
  return (url == "/" && !request->hasParam("esphome")) || url == "/scoreboard" ||
         url == "/scoreboard/" || url == "/kbgame-logo.jpg";
}

void KBGameWeb::handleRequest(AsyncWebServerRequest *request) {
  char buffer[AsyncWebServerRequest::URL_BUF_SIZE];
  const bool logo = request->url_to(buffer) == "/kbgame-logo.jpg";
  auto *response = request->beginResponse(200, logo ? "image/jpeg" : "text/html; charset=utf-8",
                                         logo ? this->logo_ : this->page_,
                                         logo ? this->logo_size_ : this->page_size_);
  if (!logo)
    response->addHeader("Content-Encoding", "gzip");
  response->addHeader("Cache-Control", "no-store");
  response->addHeader("X-Content-Type-Options", "nosniff");
  request->send(response);
}

}  // namespace esphome::kbgame_web
