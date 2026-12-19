from app.service import page_slice


def test_page_slice_first_page_is_one_based():
    assert page_slice([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 1, 3) == [1, 2, 3]


def test_page_slice_second_page_continues_after_first():
    assert page_slice([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 2, 3) == [4, 5, 6]
