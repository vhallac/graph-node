def leaf():
    return 1


def mid_left():
    return leaf()


def mid_right():
    return leaf()


def root():
    return mid_left(), mid_right()
