def handler():
    return 1


def dispatcher():
    runner = handler
    return runner()
