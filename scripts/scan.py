import re, sys
pat = re.compile(sys.argv[2], re.I)
cur = 0
for i, line in enumerate(open(sys.argv[1]), 1):
    m = re.match(r"\[PAGE (\d+)\]", line)
    if m:
        cur = int(m.group(1)); continue
    if pat.search(line):
        print(f"p{cur} L{i}: {line.rstrip()[:170]}")
