from alias_defs import original as alias

import alias_defs


def use_alias():
    return alias()


def use_plain():
    return alias_defs.original()
