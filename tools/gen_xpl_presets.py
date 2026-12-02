#!/usr/bin/env python3
"""presets/presets.json for the SDK's MPC preset files (.xpl), from tools/presets/jovian6_factory.json (the same bank that
tools/gen_presets.py puts in the PRESET menu). The SDK's build makes Presets/NNN-Folder-Name.xpl from it."""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDERS = {
    "Brass": ["Polar Brass", "Stab Brass", "Fanfare"],
    "Strings": ["Velvet Strings", "Ensemble", "Low Strings"],
    "Pads": ["Glass Pad", "Slow Sweep", "Choir Pulse", "Dark Pad"],
    "Keys": ["Poly Keys", "Clav Pluck", "E-Piano", "Harpsi", "Organ Draw"],
    "Bells": ["Bell Tree", "Metal Mallet", "Wire Bell", "Clang"],
    "Bass": ["Hard Bass", "Unison Bass", "Sub Pluck", "Res Bass"],
    "Leads": ["Sync Lead", "Sync Sweep", "Unison Lead", "Square Lead", "Res Lead", "Cross Lead"],
    "Filters": ["Hollow BPF", "Thin HPF", "Wah Chords"],
    "Arpeggios": ["Arp Pluck", "Arp Updown", "Arp Sync", "Drift Seq"],
    "FX": ["Noise Wind", "Laser Zap", "Random Bloop", "Sweep Siren"],
}
folder_of = {n: f for f, ns in FOLDERS.items() for n in ns}
bank = json.load(open(os.path.join(ROOT, "tools", "presets", "jovian6_factory.json")))["presets"]
missing = [p["name"] for p in bank if p["name"] not in folder_of]
assert not missing, "no folder for %s" % missing
order = list(FOLDERS)
out = [{"name": "Init", "number": 0}]
for f in order:      # a folder's presets together, in the bank's order
    for p in bank:
        if folder_of[p["name"]] == f:
            out.append({"folder": f, "name": p["name"], "values": p["params"]})
os.makedirs(os.path.join(ROOT, "presets"), exist_ok=True)
json.dump({"presets": out}, open(os.path.join(ROOT, "presets", "presets.json"), "w"), indent=1)
print("presets/presets.json: %d presets" % len(out))
