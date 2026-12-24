def outer():
    def helper():
        return 1


def helper():
    return outer()
