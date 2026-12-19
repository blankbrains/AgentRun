from app.service import fits_window


def test_fits_window_accepts_value_in_range():
    assert fits_window(0, -10, 10) is True


def test_fits_window_rejects_values_outside_range():
    assert fits_window(11, -10, 10) is False
    assert fits_window(-11, -10, 10) is False
