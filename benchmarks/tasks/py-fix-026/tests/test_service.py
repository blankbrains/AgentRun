from app.service import paginate


def test_paginate_first_page_is_one_based():
    assert paginate([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 1, 3) == [1, 2, 3]


def test_paginate_second_page_continues_after_first():
    assert paginate([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 2, 3) == [4, 5, 6]
