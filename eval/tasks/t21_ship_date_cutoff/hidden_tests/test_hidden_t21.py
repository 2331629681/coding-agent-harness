from datetime import date, datetime

from minishop.dates import next_business_day
from minishop.shipping import ShippingCalculator


def test_next_business_day():
    assert next_business_day(date(2024, 3, 1)) == date(2024, 3, 4)
    assert next_business_day(date(2024, 3, 2)) == date(2024, 3, 4)
    assert next_business_day(date(2024, 3, 4)) == date(2024, 3, 5)
    assert next_business_day(date(2024, 3, 1), holidays=[date(2024, 3, 4)]) == date(2024, 3, 5)
    assert next_business_day(date(2024, 3, 1), holidays=[date(2024, 3, 4), date(2024, 3, 5)]) == date(2024, 3, 6)


def test_ship_date_for():
    calc = ShippingCalculator()
    assert calc.ship_date_for(datetime(2024, 3, 1, 13, 59)) == date(2024, 3, 1)
    assert calc.ship_date_for(datetime(2024, 3, 1, 14, 0)) == date(2024, 3, 4)
    assert calc.ship_date_for(datetime(2024, 3, 2, 9, 0)) == date(2024, 3, 4)
    assert calc.ship_date_for(datetime(2024, 3, 4, 9, 0), holidays=[date(2024, 3, 4)]) == date(2024, 3, 5)
    assert calc.ship_date_for(datetime(2024, 3, 1, 16, 0), cutoff_hour=17) == date(2024, 3, 1)
    assert calc.ship_date_for(datetime(2024, 3, 1, 9, 0), cutoff_hour=8) == date(2024, 3, 4)


def test_estimate_delivery_for_order():
    calc = ShippingCalculator()
    assert calc.estimate_delivery_for_order(datetime(2024, 3, 1, 15, 0), "CA") == date(2024, 3, 7)
    assert calc.estimate_delivery_for_order(datetime(2024, 3, 1, 9, 0), "CA", "express") == date(2024, 3, 4)
    assert calc.estimate_delivery_for_order(
        datetime(2024, 3, 1, 9, 0), "CA", holidays=[date(2024, 3, 5)]
    ) == date(2024, 3, 7)
