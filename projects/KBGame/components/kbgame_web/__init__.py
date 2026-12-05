import gzip
from pathlib import Path

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import web_server_base
from esphome.components.web_server_base import CONF_WEB_SERVER_BASE_ID
from esphome.const import CONF_ID

DEPENDENCIES = ["web_server"]

kbgame_ns = cg.esphome_ns.namespace("kbgame_web")
KBGameWeb = kbgame_ns.class_("KBGameWeb", cg.Component)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(KBGameWeb),
        cv.GenerateID(CONF_WEB_SERVER_BASE_ID): cv.use_id(
            web_server_base.WebServerBase
        ),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    base = await cg.get_variable(config[CONF_WEB_SERVER_BASE_ID])
    var = cg.new_Pvariable(config[CONF_ID], base)
    await cg.register_component(var, config)

    directory = Path(__file__).parent
    page = gzip.compress((directory / "scoreboard.html").read_bytes(), mtime=0)
    logo = (directory.parents[1] / "assets" / "oranje-zwart-logo.jpg").read_bytes()
    page_data = cg.extern_progmem_array("KBGAME_PAGE", cg.uint8, list(page))
    logo_data = cg.extern_progmem_array("KBGAME_LOGO", cg.uint8, list(logo))
    cg.add(var.set_page(page_data, len(page)))
    cg.add(var.set_logo(logo_data, len(logo)))
