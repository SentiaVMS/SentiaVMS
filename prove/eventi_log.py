from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0, str(BASE))
import percorsi  # noqa: E402
import re, glob, datetime as dt, collections
files = sorted(glob.glob(str(percorsi.registro() / 'recorder.log.20*'))) + [str(percorsi.registro() / 'recorder.log')]
rx = re.compile(r'^(\S+ \S+),(\d+) INFO \[([^\]]+)\] (.*)$')
def load():
    lines = []
    for f in files:
        for l in open(f, errors='replace'):
            m = rx.match(l.rstrip('\n'))
            if not m: continue
            t = dt.datetime.strptime(m.group(1), '%Y-%m-%d %H:%M:%S').timestamp() + int(m.group(2))/1000
            lines.append((t, m.group(3), m.group(4)))
    lines.sort(key=lambda x: x[0])
    events, open_, last = [], {}, collections.defaultdict(lambda: collections.deque(maxlen=3))
    for t, cam, msg in lines:
        if msg.startswith('persona: '):
            boxes = [(float(s), int(h)) for s, h in re.findall(r'([\d.]+) h=(\d+)px', msg)]
            if cam in open_:
                open_[cam]['det'].append((t, boxes))
            else:
                last[cam].append((t, boxes))
        elif msg.startswith('EVENTO:'):
            pre = [x for x in last[cam] if t - x[0] <= 2.6]
            open_[cam] = {'cam': cam, 't0': t, 'pre': pre, 'det': [], 'votes': [], 'conf': None, 'verdict': ''}
            last[cam].clear()
        elif cam in open_:
            e = open_[cam]
            if msg.startswith('voto VLM'):
                e['votes'].append((t, msg.split(': ', 1)[1]))
            elif msg.startswith('PERSONA CONFERMATA'):
                e['conf'] = t
            elif msg.startswith('evento chiuso'):
                e['verdict'] = msg
                events.append(e); del open_[cam]
                last[cam].clear()
    return events
