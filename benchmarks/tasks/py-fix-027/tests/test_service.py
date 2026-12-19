from app.service import page_items


def test_page_items_first_page_is_one_based():
    assert page_items([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 1, 4) == [1, 2, 3, 4]


def test_page_items_second_page_continues_after_first():
    assert page_items([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 2, 4) == [5, 6, 7, 8]
