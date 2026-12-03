import re

street_patterns = [
    "^Leppävaarankatu.*",
    "^Kalevankatu.*",
    "^Mannerheimintie.*",
    "^Hämeentie.*",
    "^Aleksanterinkatu.*",
    "^Bulevardi.*",
    "^Erottajankatu.*",
    "^Fredrikinkatu.*",
    "^Pohjoisesplanadi.*",
    "^Eteläesplanadi.*",
    "^Mechelininkatu.*",
    "^Unioninkatu.*",
    "^Kaisaniemenkatu.*",
    "^Arkadiankatu.*",
    "^Runeberginkatu.*",
    "^Helsinginkatu.*",
    "^Sturenkatu.*",
    "^Sörnäisten rantatie.*",
    "^Hermannin rantatie.*",
    "^Kustaa Vaasan tie.*",
    "^Paciuksenkatu.*",
    "^Tukholmankatu.*",
    "^Huopalahdentie.*",
    "^Vihdintie.*",
    "^Itäväylä.*",
    "^Hakamäentie.*",
    "^Tehtaankatu.*",
    "^Lönnrotinkatu.*",
    "^Albertinkatu.*",
    "^Annankatu.*",
    "^Kaivokatu.*",
    "^Mikkolantie.*",
    "^Otakaari.*",
    "^Länsiväylä.*",
    "^Matinkyläntie.*",
    "^Tapiolantie.*",
    "^Espoonlahdenkatu.*",
    "^Turuntie.*",
    "^Tikkurilantie.*",
    "^Korsontie.*",
    "^Vantaanportinkatu.*",
    "^Lentoasemantie.*",
]

map_coordinates = {
    "^Leppävaarankatu.*": (60.2186, 24.8126),
    "^Kalevankatu.*": (60.1669, 24.9348),
    "^Mannerheimintie.*": (60.1719, 24.9381),
    "^Hämeentie.*": (60.1841, 24.9532),
    "^Aleksanterinkatu.*": (60.1692, 24.9482),
    "^Bulevardi.*": (60.1656, 24.9355),
    "^Erottajankatu.*": (60.1665, 24.9436),
    "^Fredrikinkatu.*": (60.1652, 24.9386),
    "^Pohjoisesplanadi.*": (60.1679, 24.9512),
    "^Eteläesplanadi.*": (60.1668, 24.9508),
    "^Mechelininkatu.*": (60.1755, 24.9228),
    "^Unioninkatu.*": (60.1715, 24.9498),
    "^Kaisaniemenkatu.*": (60.1742, 24.9456),
    "^Arkadiankatu.*": (60.1726, 24.9316),
    "^Runeberginkatu.*": (60.1774, 24.9247),
    "^Helsinginkatu.*": (60.1859, 24.9438),
    "^Sturenkatu.*": (60.1915, 24.9462),
    "^Sörnäisten rantatie.*": (60.1828, 24.9625),
    "^Hermannin rantatie.*": (60.1945, 24.9698),
    "^Kustaa Vaasan tie.*": (60.2035, 24.9675),
    "^Paciuksenkatu.*": (60.1904, 24.9065),
    "^Tukholmankatu.*": (60.1889, 24.9154),
    "^Huopalahdentie.*": (60.2054, 24.9012),
    "^Vihdintie.*": (60.2145, 24.8845),
    "^Itäväylä.*": (60.2055, 25.0355),
    "^Hakamäentie.*": (60.2015, 24.9345),
    "^Tehtaankatu.*": (60.1585, 24.9455),
    "^Lönnrotinkatu.*": (60.1645, 24.9332),
    "^Albertinkatu.*": (60.1628, 24.9342),
    "^Annankatu.*": (60.1662, 24.9382),
    "^Kaivokatu.*": (60.1708, 24.9415),
    "^Mikkolantie.*": (60.2365, 24.9785),
    "^Otakaari.*": (60.1865, 24.8285),
    "^Länsiväylä.*": (60.1685, 24.8255),
    "^Matinkyläntie.*": (60.1615, 24.7465),
    "^Tapiolantie.*": (60.1795, 24.8055),
    "^Espoonlahdenkatu.*": (60.1515, 24.6515),
    "^Turuntie.*": (60.2165, 24.7655),
    "^Tikkurilantie.*": (60.2935, 25.0415),
    "^Korsontie.*": (60.3495, 25.0765),
    "^Vantaanportinkatu.*": (60.2915, 24.9415),
    "^Lentoasemantie.*": (60.3175, 24.9635),
}

def _lookup_coordinates(address: str) -> tuple[float, float] | None:
    """Return map coordinates for the first matching street pattern, or None."""
    normalized = address.strip()
    for pattern in street_patterns:
        if re.match(pattern, normalized, re.IGNORECASE):
            return map_coordinates.get(pattern)
    return None


def distance(a: str, b: str) -> float | None:
    """Return Euclidean coordinate distance between two known addresses, or None."""
    coords_a = _lookup_coordinates(a)
    coords_b = _lookup_coordinates(b)
    if coords_a is None or coords_b is None:
        return None
    return ((coords_a[0] - coords_b[0]) ** 2 + (coords_a[1] - coords_b[1]) ** 2) ** 0.5
