from ulauncher.utils.fuzzy_search import _normalize, get_matching_blocks, get_score


def test_normalize() -> None:
    assert _normalize("Virransäästö") == "virransaasto"
    assert _normalize("Éditeur d’image GIMP") == "editeur dimage gimp"  # noqa: RUF001
    assert _normalize("Ögbelgilengen Uyğulamalar") == "ogbelgilengen uygulamalar"
    assert _normalize("Füße") == "fusse"
    assert _normalize("Вычислитель") == "вычислитель"
    assert _normalize("مُحَرِّر") == "محرر"


def test_get_matching_indexes() -> None:
    assert get_matching_blocks("thfima", "Thunar File Manager") == ([(0, "Th"), (7, "Fi"), (12, "Ma")], 6)
    assert get_matching_blocks("fuss", "Fußball") == ([(0, "Fuß")], 4)
    assert get_matching_blocks("gimp", "Éditeur d’image GIMP") == ([(16, "GIMP")], 4)  # noqa: RUF001
    assert get_matching_blocks("sxs", "ß") == ([(0, "ß")], 2)
    assert get_matching_blocks("editor", "A text editor " * 20) == ([(7, "editor")], 6)


def test_get_score() -> None:
    assert get_score("calc", "Contacts") < get_score("calc", "LibreOffice Calc")
    assert get_score("pla", "Pycharm") < get_score("pla", "Google Play Music")
    assert get_score("", "LibreOffice Calc") == 0
    assert get_score("0", "LibreOffice Calc") == 0
    assert get_score("straße", "Straße") <= 100


def test_get_score__min_score() -> None:
    for name in ["tac", "Contacts", "cat b", "cart", "Cät"]:
        score = get_score("cat", name, 0)
        assert score > 0
        assert get_score("cat", name, score - 1) == score
    assert get_score("cat", "car", 66) > 66
    assert get_score("cat", "car", 67) == 0
