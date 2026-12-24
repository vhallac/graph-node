class C:
    def m(self):
        return 1


def original():
    return 1


def outer():
    def inner():
        return 1
    return inner
