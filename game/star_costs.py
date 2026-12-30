"""What each star level costs, in stars of that sign (facts only).

Source: https://shminer.miraheze.org/wiki/Stargazing, "Stars" table, read
2026-12-25. Checked in game the same day: Aries 21 = 10408, Libra 19 = 13323,
Libra 20 = 16653, Aquarius 10 = 44274, Orion 2 = 125e3; on
2026-12-28 Orion 8 = 524e3, Hercules 2 = 175e3; on 2026-12-31 Draco 4 = 422500
(its table read from the wiki that day). COSTS[sign][0] is the cost of level 2
(a discovered star starts at level 1).

Only levels the current caps can reach are listed (base cap + 2, the most
"Star Level Caps" gives; Black Hole levels raise some caps further, and there
the wiki's costs jump by orders of magnitude). A level that is not listed has
no known cost and is never treated as affordable; the Stars page itself shows
the real cost before anything is bought.
"""
_LOW = (150, 188, 234, 293, 366, 458, 572, 715, 894, 1118, 1397, 1746, 2183, 2728, 3411, 4263, 5329,
        6661, 8327, 10408, 13010)
_MID = (300, 375, 469, 586, 732, 916, 1144, 1431, 1788, 2235, 2794, 3492, 4366, 5457, 6821, 8527, 10658,
        13323, 16653, 20817, 26021)

COSTS = {
    "aries": _LOW,
    "taurus": _LOW,
    "gemini": _LOW,
    "cancer": _MID,
    "leo": (10000, 30000, 90000, 270000),
    "virgo": _MID + (32526, 40658, 50822, 63527, 79409),
    "libra": _MID,
    "scorpio": (150, 173, 198, 228, 262, 302, 347, 399, 459, 528, 607, 698, 803, 923, 1061, 1221, 1404,
                1614, 1856, 2135, 2455, 2823, 3247, 3734, 4294, 4938, 5679, 6530, 7510, 8636, 9932,
                11422, 13135, 15105, 17371, 19976, 22973, 26419, 30381, 34939, 40180, 46206, 53137,
                61108, 70274, 80815, 92938, 106878, 122910, 141347, 162549),
    "sagittarius": (500, 625, 781, 977, 1221, 1526, 1907, 2384, 2980, 3725, 4657, 5821, 7276, 9095,
                    11369, 14211),
    "capricorn": _MID,
    "aquarius": (3000, 4200, 5880, 8232, 11525, 16135, 22589, 31624, 44274, 61983, 86776),
    "pisces": (100000, 169000, 285610),
    "ophiuchus": (125000, 225000, 405000),
    "orion": (125000, 158750, 201613, 256048, 325181, 412980, 524484, 666095, 845940, 1074344, 1364417,
              1732810, 2200669, 2794849, 3549459, 4507812, 5724922, 7270651, 9233726, 11726832, 14893077),
    "hercules": (175000, 225750, 291218, 375671, 484615, 625153, 806448, 1040318, 1342010, 1731193, 2233239,
                 2880878, 3716333, 4794069, 6184349, 7977810, 10291375, 13275874, 17125878, 22092382, 28499173),
    "draco": (250000, 325000, 422500, 549250, 714025, 928233, 1206702, 1568713, 2039327, 2651125, 3446462,
              4480401, 5824521, 7571878, 9843441, 12796473, 16635415, 21626040, 28113852, 36548007, 47512409),
}


def cost(sign, level):
    """Stars needed to go from `level` to `level + 1`, or None when unknown.
    A star read as level 0 is priced like level 1: its real first cost is not
    known, and the page decides anyway."""
    table = COSTS.get(sign)
    index = max(1, int(level)) - 1
    return table[index] if table is not None and index < len(table) else None
