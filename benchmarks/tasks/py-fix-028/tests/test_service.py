from app.service import get_page


def test_get_page_first_page_is_one_based():
    assert get_page([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 1, 2) == [1, 2]


def test_get_page_second_page_continues_after_first():
    assert get_page([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 2, 2) == [3, 4]
