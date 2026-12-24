def d_a(f):
    return f


def d_b(f):
    return f


@d_a
@d_b
def deco_target(x):
    # leading comment
    y = inline(x)

    # middle comment
    z = inline(y)

    return y + z


def inline(v):
    return v


async def fetch(url):
    data = url
    return data
