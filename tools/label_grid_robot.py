"""ssp.label_grid on the upright label crops cut from the robot bag (out/bag_labels/<bag>/<frame>_<label px>.jpg)."""
import sys, os, glob, cv2, collections
sys.path.insert(0, '.')
from ssp.label_grid import read_grid, sticker_year
files = sorted(glob.glob('out/bag_labels/all_20261128_214907/[0-9]*_*.jpg'))
bins = collections.OrderedDict((b, [0, 0, 0, 0, 0]) for b in ((100, 150), (150, 200), (200, 250), (250, 300)))   # crops, grid found, empty, one month, several
found = []
years = 0
for f in files:
    px = int(os.path.basename(f)[:-4].split('_')[1])
    r = read_grid(cv2.imread(f))
    b = next(k for k in bins if k[0] <= px < k[1])
    bins[b][0] += 1
    if r.found:
        bins[b][1] += 1; bins[b][2 if not r.months else 3 if len(r.months) == 1 else 4] += 1
        found.append((os.path.basename(f), px, r.months, r.confidence, r.grid_fit))
    if px >= 250 and sticker_year(cv2.imread(f))[0]: years += 1
print('crops', len(files))
for b, v in bins.items():
    print(f"  label {b[0]}..{b[1]} px: {v[0]} crops, grid found in {v[1]} (empty {v[2]}, one month {v[3]}, several {v[4]})")
print('sticker year read on crops of 250 px and more:', years)
print('found:', found[:25])
