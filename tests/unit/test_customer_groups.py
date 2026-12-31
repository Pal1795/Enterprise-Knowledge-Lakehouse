from knowledge_lakehouse.transforms.customer_matching import group_connected


def test_linked_records_share_the_lowest_id() -> None:
    assert group_connected([(5, 9), (2, 9), (20, 30)]) == {5: 2, 9: 2, 2: 2, 20: 20, 30: 20}


def test_order_of_pairs_does_not_matter() -> None:
    pairs = [(1, 2), (3, 4), (2, 3), (7, 8)]
    assert group_connected(pairs) == group_connected(reversed(pairs))
