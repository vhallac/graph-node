def handler():
    return 1


def mixed():
    runner = handler
    return unresolved_name() + runner()
