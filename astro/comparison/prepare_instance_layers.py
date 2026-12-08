"""Expose existing independent SAM masks to the viewer, without inference."""
from base64 import b64encode
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np


ROOT = Path(__file__).resolve().parent


def encode(path, rows):
    with np.load(path, allow_pickle=False) as masks:
        width, height = int(masks["width"]), int(masks["height"])
        bounds, offsets = masks["bounds"], masks["offsets"]
        indices, packed = masks["row_indices"], masks["packed"]
        areas = masks["selected_area"]
        assert bounds.shape == (len(indices), 4) and len(areas) == rows
        assert len(offsets) == len(indices) + 1 and offsets[0] == 0 and offsets[-1] == len(packed)
        assert len(set(map(int, indices))) == len(indices)
        records = []
        for (x0, y0, x1, y1), start, stop, row in zip(bounds, offsets, offsets[1:], indices):
            assert 0 <= x0 <= x1 < width and 0 <= y0 <= y1 < height and 0 <= row < rows
            size = int((x1 - x0 + 1) * (y1 - y0 + 1))
            assert stop - start == (size + 7) // 8
            assert np.unpackbits(packed[start:stop], count=size).sum() == areas[row]
            records.append([*map(int, (row, x0, y0, x1, y1, start, areas[row]))])
    return {"width": width, "height": height, "instances": records,
            "packed": b64encode(packed.tobytes()).decode("ascii")}


def main():
    catalog = json.loads((ROOT / "viewer_catalog.json").read_text())
    resources, roots = catalog["resources"], catalog["roots"]

    def path_for(identifier):
        entry = resources[identifier]
        return Path(roots[entry["root"]]) / entry["relative"]

    out = ROOT / "web/sam-instances"
    out.mkdir(parents=True, exist_ok=True)
    done = set()
    for item in catalog["experiments"]:
        if item["kind"] != "sam":
            continue
        for group in item["groups_data"].values():
            for panel in group["panels"].values():
                info = json.loads(path_for(panel["metadata"]).read_text())
                identifier = info.get("mask_instances")
                if identifier and identifier not in done:
                    data = encode(path_for(identifier), len(info["catalogs"]))
                    dest = out / f"{identifier}.json"
                    with NamedTemporaryFile(mode="w", encoding="ascii", dir=out, delete=False) as temp:
                        json.dump(data, temp, separators=(",", ":"))
                    Path(temp.name).replace(dest)
                    dest.chmod(0o644)
                    done.add(identifier)
    print(f"Published {len(done)} exact instance-mask layers")


if __name__ == "__main__":
    main()
