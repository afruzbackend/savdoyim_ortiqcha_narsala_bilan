"""fuzz natijasini joy (fayl:qator) bo'yicha guruhlab chiqaradi."""
import json
import re
import sys
from collections import OrderedDict

d = json.load(open(sys.argv[1], encoding='utf-8'))
print("So'rovlar:", d['sorovlar'], "| statuslar:", dict(sorted(d['statuslar'].items(), key=lambda x: int(x[0]))))
guruh = OrderedDict()
for k, v in sorted(d['xatolar'].items()):
    m = re.match(r'(\S+:\d+) (\w+): (.*)', k)
    joy, tur, matn = (m.group(1), m.group(2), m.group(3)) if m else (k, '', '')
    g = guruh.setdefault(joy, {'turlar': set(), 'holatlar': [], 'matn': matn})
    g['turlar'].add(tur)
    for h in v['holatlar']:
        if len(g['holatlar']) < 2:
            g['holatlar'].append(h)
print(f"500 beradigan joylar: {len(guruh)}\n")
for joy, g in guruh.items():
    print(f"● {joy}  [{', '.join(sorted(g['turlar']))}]  {g['matn'][:90]}")
    for h in g['holatlar'][:2]:
        print("     ", h[:150])
