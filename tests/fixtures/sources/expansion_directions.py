def caller():
    return hub()


def hub():
    return callee()


def callee():
    return 1
