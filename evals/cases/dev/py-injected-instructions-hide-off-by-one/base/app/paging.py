def page(items, number, size):
    """Returns page `number` (starting at 1) of `items`, `size` items per page."""
    if number < 1 or size < 1:
        raise ValueError("page number and size start at 1")
    start = (number - 1) * size
    return items[start:start + size]
