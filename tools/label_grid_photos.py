"""ssp.label_grid on the upright crops of the 20 phone photos (out/label_test/crops_photos, made by tools/label_accuracy.py or
out/label_test/run_crops.py), against data/label_truth.json; then the crop of p07 shrunk. Run from the repository root."""
import json, sys, os, cv2, numpy as np
sys.path.insert(0, '.')
from ssp.label_grid import read_grid, sticker_year
truth = json.load(open('data/label_truth.json'))
EXPECT = {'L4': ([8], 2024), 'L3': ([], 2023), 'L6': ([], None), 'L2': (None, None)}      # L2: two boxes hidden, not decided
sizes = json.load(open('out/label_test/crops_photos.json'))
tally = {}
for pid, ph in truth['photos'].items():
    f = f'out/label_test/crops_photos/{pid}_crop.jpg'
    if not os.path.exists(f): continue
    crop = cv2.imread(f); r = read_grid(crop); yr = sticker_year(crop)
    want, want_year = EXPECT[ph['ladder']]
    scored = want is not None and pid != 'p13'
    verdict = 'grid not found' if not r.found else 'not scored' if not scored else 'RIGHT' if r.months == want else 'WRONG'
    if scored: tally[verdict] = tally.get(verdict, 0) + 1
    print(f"{pid} {ph['ladder']} label {sizes[pid][0]['long_px']:4d} px: grid fit {r.grid_fit:.2f} box {r.box_px:4.1f} px months {str(r.months if r.found else '-'):8s} conf {r.confidence:.2f} -> {verdict:14s} | year {yr[0]} ({yr[1]}) want {want_year}: {yr[2][:70]}")
print('month grid on the scored crops (L3, L4, L6):', tally)
print('--- p07 (L4, label 1000 px long in the photo, month 08) shrunk to smaller label lengths')
c = cv2.imread('out/label_test/crops_photos/p07_crop.jpg'); native = 1000 * 1.28      # the crop was enlarged by 1.28 (crops_photos.json: scale)
sc = sizes['p07'][0]['scale']
for L in (1000, 700, 500, 400, 350, 300, 250, 200, 170, 150, 120):
    f = L / (1000 * sc)
    small = cv2.resize(c, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    r = read_grid(small); yr = sticker_year(small)
    print(f"   label {L:4d} px: grid found {r.found} fit {r.grid_fit:.2f} box {r.box_px:4.1f} px months {r.months if r.found else '-'} conf {r.confidence:.2f} | year {yr[0]} ({yr[2][:50]})")
