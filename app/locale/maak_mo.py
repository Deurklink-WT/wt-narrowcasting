"""Zet de .po-bestanden in deze map om naar .mo (zonder gettext-tools)."""
import ast
import struct
from pathlib import Path


def parse(po_text):
    entries, key, cur = {}, None, None
    for line in po_text.splitlines() + [""]:
        line = line.strip()
        if line.startswith("msgid "):
            key, cur = ast.literal_eval(line[6:]), "id"
        elif line.startswith("msgstr "):
            val, cur = ast.literal_eval(line[7:]), "str"
            entries[key] = val
        elif line.startswith('"') and cur == "id":
            key += ast.literal_eval(line)
        elif line.startswith('"') and cur == "str":
            entries[key] += ast.literal_eval(line)
    return entries


def write_mo(entries, path):
    keys = sorted(entries)
    ids = b"".join(k.encode() + b"\0" for k in keys)
    strs = b"".join(entries[k].encode() + b"\0" for k in keys)
    n = len(keys)
    start_ids = 7 * 4 + n * 16
    start_strs = start_ids + len(ids)
    koffs, voffs, o = [], [], 0
    for k in keys:
        koffs += [len(k.encode()), start_ids + o]
        o += len(k.encode()) + 1
    o = 0
    for k in keys:
        voffs += [len(entries[k].encode()), start_strs + o]
        o += len(entries[k].encode()) + 1
    out = struct.pack("Iiiiiii", 0x950412DE, 0, n, 7 * 4, 7 * 4 + n * 8, 0, 0)
    out += struct.pack(f"{2 * n}i", *koffs) + struct.pack(f"{2 * n}i", *voffs) + ids + strs
    path.write_bytes(out)


if __name__ == "__main__":
    for po in Path(__file__).parent.rglob("*.po"):
        write_mo(parse(po.read_text(encoding="utf-8")), po.with_suffix(".mo"))
        print("gemaakt:", po.with_suffix(".mo"))
