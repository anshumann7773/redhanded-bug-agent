def total(prices, discount=0):
    """The sum of the prices, with a discount in percent."""
    if not prices:
        return None
    return round(sum(prices) * (100 - discount) / 100, 2)


def cheapest(prices):
    return min(prices)
