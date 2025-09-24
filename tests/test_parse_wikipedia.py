from src.parse_wikipedia import parse_city_info

SAMPLE_HTML_SECTIONS = """
<html><body>
  <h1 id="firstHeading">Ciudad Demo</h1>
  <table class="infobox">
    <tr><th>Departamento</th><td>Antioquia</td></tr>
    <tr><th>Población</th><td>1.234.567 (2023)</td></tr>
    <tr><th>Superficie</th><td>382 km²</td></tr>
    <tr><th>Altitud</th><td>2.600 m s.n.m.</td></tr>
    <tr><th>Gentilicio</th><td>demoenses</td></tr>
    <tr><th>PIB</th><td>3.4 billones COP</td></tr>
    <tr><th>Comunas</th><td>6 comunas urbanas</td></tr>
    <tr><th>Alcalde</th><td>Maria Demo</td></tr>
  </table>
  <span class="geo">4.0000; -74.0000</span>

  <h2><span class="mw-headline">Clima</span></h2>
  <p>Clima templado con precipitaciones frecuentes.</p>

  <h2><span class="mw-headline">Fiestas mayores</span></h2>
  <p>La Fiesta Mayor de la Ciudad se celebra en agosto.</p>
</body></html>
"""

SAMPLE_HTML_KEYWORDS = """
<html><body>
  <h1 id="firstHeading">Ciudad Sin Secciones</h1>
  <p>Las comunas de la ciudad incluyen barrios históricos y zonas suburbanas.</p>
  <p>Los festivales de música y teatro atraen turismo y celebraciones populares.</p>
  <p>Su superficie total es de 150 km² según datos oficiales.</p>
</body></html>
"""


def test_sections_extraction_and_area():
    data = parse_city_info(SAMPLE_HTML_SECTIONS, url="https://es.wikipedia.org/wiki/Ciudad_Demo")
    assert data["departamento"] == "Antioquia"
    assert data["poblacion"] == "1234567"
    assert data["superficie"] == "382"
    assert data["altitud"] == "2600"
    assert data["gentilicio"] == "demoenses"
    assert data["alcalde"] == "Maria Demo"
    assert data["coordenadas"] == "4.0000; -74.0000"
    assert "precipitaciones" in data["clima"].lower()
    assert "fiesta mayor" in data["fiestas_mayores"].lower()


def test_keyword_harvesting_and_area_fallback():
    data = parse_city_info(SAMPLE_HTML_KEYWORDS, url="https://es.wikipedia.org/wiki/Ciudad_Sin_Secciones")
    assert data["superficie"] == "150"
    assert "comunas" in data["comunas"].lower()
    assert "festivales" in data["fiestas_mayores"].lower()
    assert data["clima"] == "no se encontro"


def test_lead_paragraphs():
    html = """
<html><body>
  <div id="mw-content-text">
    <p>Esta es la introducción de la ciudad.</p>
    <p>Más texto introductorio.</p>
    <h2>Historia</h2>
    <p>Historia aquí.</p>
  </div>
</body></html>
"""
    data = parse_city_info(html, "https://example.com")
    assert "introducción" in data["summary"]
    assert "Más texto introductorio" in data["summary"]


def test_build_summary_no_content():
    html = "<html><body><div id='mw-content-text'></div></body></html>"
    data = parse_city_info(html, "https://example.com")
    assert data["summary"] == "no se encontro"


def test_build_summary_with_sections():
    html = """
<html><body>
  <div id="mw-content-text">
    <p>Lead paragraph.</p>
    <h2><span class="mw-headline">Clima</span></h2>
    <p>Clima templado.</p>
    <h2><span class="mw-headline">Economía</span></h2>
    <p>Económica fuerte.</p>
  </div>
</body></html>
"""
    data = parse_city_info(html, "https://example.com")
    assert "Lead paragraph" in data["summary"]
    assert "Clima templado" in data["summary"]
    assert "Económica fuerte" in data["summary"]
