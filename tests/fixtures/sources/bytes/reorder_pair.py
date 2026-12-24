def d_a(f):
    return f


def d_b(f):
    return f


@d_a
@d_b
def before(x):
    return x


@d_b
@d_a
def after(x):
    return x
