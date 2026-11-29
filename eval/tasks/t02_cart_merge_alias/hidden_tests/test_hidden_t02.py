from minishop.cart import Cart


def test_merge_does_not_alias(catalog):
    guest = Cart()
    guest.add(catalog["GAD-2"], 1)
    user = Cart()
    user.add(catalog["WID-1"], 1)
    user.merge(guest)
    assert user.get("GAD-2").quantity == 1
    user.add(catalog["GAD-2"], 2)
    assert user.get("GAD-2").quantity == 3
    assert guest.get("GAD-2").quantity == 1
    user.set_quantity("GAD-2", 9)
    assert guest.get("GAD-2").quantity == 1
    guest.set_quantity("GAD-2", 4)
    assert user.get("GAD-2").quantity == 9


def test_merge_sums_existing(catalog):
    a = Cart()
    a.add(catalog["WID-1"], 2)
    b = Cart()
    b.add(catalog["WID-1"], 3)
    a.merge(b)
    assert a.get("WID-1").quantity == 5
    assert b.get("WID-1").quantity == 3
