"""Offline tests of the landing page at / and of the browser redirect from /mcp."""
import asyncio

from starlette.testclient import TestClient

from impactu_mcp import landing
from impactu_mcp.server import app, mcp

BROWSER = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
client = TestClient(app, base_url="https://mcp.example.org")


def test_browsers_get_the_landing_page_with_this_servers_url():
    r = client.get("/", headers={"accept": BROWSER})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert r.headers["vary"] == "accept"
    assert "https://mcp.example.org/mcp" in r.text
    assert "{{" not in r.text


def test_the_font_is_served_by_this_server():
    page = client.get("/", headers={"accept": BROWSER}).text
    assert 'url("/static/montserrat.woff2")' in page and "fonts.googleapis" not in page
    r = client.get("/static/montserrat.woff2")
    assert r.status_code == 200 and r.headers["content-type"] == "font/woff2" and r.content[:4] == b"wOF2"


def test_scripts_still_get_json():
    r = client.get("/", headers={"accept": "application/json"})
    assert r.json()["mcp_endpoint"] == "https://mcp.example.org/mcp"
    assert "mcp.impactu.colav.co" not in r.json()["how_to_use"]


def test_every_tool_is_described_on_the_page():
    page = landing.render("https://x/mcp", "https://api.impactu.colav.co", "0")
    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert names and all(f"<code>{n}</code>" in page for n in names)


def test_dev_api_gets_a_notice():
    dev = landing.render("https://x/mcp", "https://api.dev.impactu.colav.co", "0")
    prod = landing.render("https://x/mcp", "https://api.impactu.colav.co", "0")
    assert "Servidor de desarrollo" in dev and "impactu-dev" in dev
    assert "Servidor de desarrollo" not in prod and 'class="pill pill-dev"' not in prod


def test_request_text_is_escaped_and_not_expanded():
    page = landing.render('https://"><script>{{dev_notice}}/mcp', "https://api.impactu.colav.co", "0")
    assert "<script>{{" not in page and "&lt;script&gt;{{dev_notice}}" in page


def test_browsers_opening_the_endpoint_go_to_the_landing_page():
    r = client.get("/mcp", headers={"accept": BROWSER}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/"
    # any other GET is left to the MCP transport (which needs the app's lifespan running); a GET that asks for
    # text/event-stream would open a stream that never ends, so ask for JSON, which the transport refuses at once
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        r = c.get("/mcp", headers={"accept": "application/json"}, follow_redirects=False)
    assert r.status_code == 406
