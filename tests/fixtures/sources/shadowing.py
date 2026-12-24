def helper():
    return "module"


def outer():
    def helper():
        return "local"

    return helper()
