from app.globmatch import matches


def test_star_does_not_cross_segments():
    assert matches("app/service.py", "app/*.py") is True
    assert matches("app/sub/x.py", "app/*.py") is False


def test_double_star_matches_zero_or_more_segments():
    assert matches("app/sub/x.py", "app/**/*.py") is True
    assert matches("x.py", "**/*.py") is True
    assert matches("app/service.py", "app/**/*.py") is True


def test_paths_are_normalized():
    assert matches("./app//service.py", "app/*.py") is True
