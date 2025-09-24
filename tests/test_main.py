import pandas as pd


def test_run_with_direct_city(monkeypatch, tmp_path):
    from src import main as main_module

    sample_html = """
    <html><body>
      <h1 id=\"firstHeading\">Ciudad Demo</h1>
      <table class=\"infobox\">
        <tr><th>Departamento</th><td>Antioquia</td></tr>
        <tr><th>Población</th><td>1.234.567 (2022)</td></tr>
        <tr><th>Superficie</th><td>382 km²</td></tr>
        <tr><th>Alcalde</th><td>Maria Demo</td></tr>
      </table>
      <span class=\"geo\">4.0000; -74.0000</span>
      <h2><span class=\"mw-headline\">Clima</span></h2>
      <p>Clima templado y húmedo con lluvias regulares.</p>
    </body></html>
    """

    class DummyMetadata:
        url = "https://es.wikipedia.org/wiki/Ciudad_Demo"
        page_id = 123
        rev_id = 456
        last_modified = "2024-01-01T00:00:00Z"
        wikidata_id = "Q123"

        def to_dict(self):
            return {
                "url": self.url,
                "page_id": self.page_id,
                "rev_id": self.rev_id,
                "last_modified": self.last_modified,
                "wikidata_id": self.wikidata_id,
            }

    class DummyCache:
        def set(self, *args, **kwargs):
            self.args = (args, kwargs)

    class DummyClient:
        def __init__(self):
            self.cache = DummyCache()

        def get_page_metadata(self, ciudad: str):
            self.last_city = ciudad
            return DummyMetadata()

        def fetch_html(self, metadata, ciudad: str):
            return sample_html, {}

        def get_section_text(self, *args, **kwargs):
            return None

    class DummyWikidataClient:
        def __init__(self):
            self.calls = []

        def get_city_data(self, qid: str):
            self.calls.append(qid)
            return {
                "pib": "1200",
                "gentilicio": "demoense",
            }

    dummy_client = DummyClient()
    dummy_wikidata = DummyWikidataClient()
    monkeypatch.setattr(main_module, "WikipediaClient", lambda: dummy_client)
    monkeypatch.setattr(main_module, "WikidataClient", lambda: dummy_wikidata)

    original_between = main_module.settings.between_requests
    main_module.settings.between_requests = 0
    out_file = tmp_path / "ciudad_demo.xlsx"
    try:
        main_module.run(None, out_file, cities=["Ciudad Demo"])
    finally:
        main_module.settings.between_requests = original_between

    assert dummy_client.last_city == "Ciudad Demo"
    assert dummy_wikidata.calls == ["Q123"]
    assert out_file.exists()

    df = pd.read_excel(out_file)
    assert list(df.columns) == ["id", "ciudad", "resumen", "fuente_url"]
    assert df.loc[0, "ciudad"] == "Ciudad Demo"
    assert df.loc[0, "fuente_url"] == "https://es.wikipedia.org/wiki/Ciudad_Demo"
    assert "Clima templado" in df.loc[0, "resumen"]
