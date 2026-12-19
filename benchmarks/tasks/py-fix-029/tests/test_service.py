from app.service import slice_page


def test_slice_page_first_page_is_one_based():
    assert slice_page([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 1, 5) == [1, 2, 3, 4, 5]


def test_slice_page_second_page_continues_after_first():
    assert slice_page([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 2, 5) == [6, 7, 8, 9, 10]
