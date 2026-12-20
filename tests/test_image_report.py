from cardbot.catalog.report import format_report, image_report


class FakeCatalog:
    def __init__(self, data):
        self.data = data  # lingua -> id set -> set (o None)

    async def list_sets(self, lang):
        return [{"id": k, "name": k} for k in self.data.get(lang, {})]

    async def get_set(self, lang, set_id):
        return self.data[lang][set_id]


def _cards(*imgs):
    return [{"id": f"c{i}", "image": im} for i, im in enumerate(imgs)]


DATA = {
    "it": {
        "a": {"name": "Alfa", "cards": _cards("x", None, "y")},
        "b": {"name": "Beta", "cards": _cards("x", "y")},
        "c": {"name": "Gamma", "cards": _cards(None, None, "", "z")},
        "d": None,
    },
    "en": {"e": {"name": "Eps", "cards": _cards(None)}},
}


async def test_conteggi_ordine_e_totali():
    it, en = await image_report(FakeCatalog(DATA), ["it", "en"])
    assert [(r.set_id, r.missing, r.total) for r in it.rows] == [("c", 3, 4), ("a", 1, 3)]
    assert (it.missing, it.total) == (4, 9)
    assert (en.missing, en.total) == (1, 1)


async def test_set_non_trovato_saltato_e_formato():
    out = format_report(await image_report(FakeCatalog(DATA), ["it"]))
    assert out.splitlines() == ["it  c  Gamma  3/4", "it  a  Alfa  1/3", "TOTALE it: 4/9 carte senza foto"]
