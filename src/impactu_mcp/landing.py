"""Landing page (in Spanish) that browsers get at /: what the connector is and how to add it to Claude or ChatGPT."""
import html
import re
from importlib.resources import files
from urllib.parse import quote, urlsplit

TEMPLATE = files(__package__).joinpath("landing.html").read_text(encoding="utf-8")
FONT = files(__package__).joinpath("static", "montserrat.woff2").read_bytes()  # Montserrat, latin subset, variable weight

# the ImpactU mark (without the word), as the tab icon
FAVICON = "data:image/svg+xml," + quote(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 325 325"><g fill="#46B3B3">'
    '<path d="M324.9 183.7h-65.1c-7.3 0-15.4-4.4-15.4-13.1v-17.2c0-8.7 8-13.2 15.4-13.2h65.1V66.4h-66.4v1.9c0 37.9-22.8 69-68.5 69h-2.5v49.1h2.5c45.7 0 68.5 31.1 68.5 69v1.9h66.4z"/>'
    '<path d="M138.3 186.5v-49.1h-2.5c-45.7 0-68.5-31.1-68.5-69v-1.9H0v73.7h66c7.3 0 15.4 4.4 15.4 13.1v17.2c0 8.7-8 13.1-15.4 13.1H0v73.7h67.3v-1.9c0-37.9 22.8-69 68.5-69z"/>'
    '<path d="M256.6 257.5c-37.9 0-69-22.8-69-68.5v-2.5h-49.1v2.5c0 45.7-31.1 68.5-69 68.5h-1.9V325h73.7v-66c0-7.3 4.4-15.4 13.1-15.4h17.2c8.7 0 13.1 8 13.1 15.4v66h73.7v-67.5z"/>'
    '<path d="M138.3 134.9v2.5h49.1v-2.5c0-45.7 31.1-68.5 69-68.5h1.9V0h-73.7v65.1c0 7.3-4.4 15.4-13.1 15.4h-17.2c-8.7 0-13.2-8-13.2-15.4V0H67.5v66.4h1.9c37.9 0 68.9 22.9 68.9 68.5z"/>'
    "</g></svg>"
)

DEV_NOTICE = (
    '<p class="notice"><strong>Servidor de desarrollo.</strong> Responde con los datos de prueba de ImpactU '
    "(<code>{api}</code>), que pueden diferir de los publicados en impactu.colav.co: los identificadores y los "
    "conteos pueden cambiar sin aviso.</p>"
)


def is_dev(api_base: str) -> bool:
    """True for a development API such as https://api.dev.impactu.colav.co."""
    return "dev" in (urlsplit(api_base).hostname or "").split(".")


def render(mcp_url: str, api_base: str, version: str) -> str:
    dev = is_dev(api_base)
    values = {
        "favicon": FAVICON,
        "mcp_url": html.escape(mcp_url),
        "connector_name": "ImpactU dev" if dev else "ImpactU",
        "server_name": "impactu-dev" if dev else "impactu",
        "dev_badge": ' <span class="pill pill-dev">dev</span>' if dev else "",
        "dev_notice": DEV_NOTICE.format(api=html.escape(api_base)) if dev else "",
        "api_base": html.escape(api_base),
        "version": html.escape(version),
    }
    # one pass, so text that comes from the request (the host name in mcp_url) is never expanded again
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], TEMPLATE)
