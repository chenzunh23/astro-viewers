"""Lossless numerical tiles. Display transformations never alter science pixels."""

import hashlib
import json
import struct
import threading
from collections import OrderedDict

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from numcodecs import Zstd


def encode(array, metadata):
    array = np.ascontiguousarray(array, dtype=array.dtype.newbyteorder("<"))
    raw = array.tobytes()
    shuffled = np.frombuffer(raw, dtype="u1").reshape(-1, array.itemsize).T.copy().tobytes()
    compressed = Zstd(level=1).encode(shuffled)
    use_compressed = len(compressed) < len(raw)
    payload = compressed if use_compressed else raw
    header = {
        **metadata,
        "shape": list(array.shape),
        "dtype": array.dtype.str,
        "byteLength": len(raw),
        "payloadLength": len(payload),
        "codec": "zstd" if use_compressed else "none",
        "shuffle": array.itemsize if use_compressed else 0,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
    document = json.dumps(header, separators=(",", ":"), allow_nan=False).encode()
    return struct.pack("<I", len(document)) + document + payload


def image_metadata(catalog, resource_id):
    resource = catalog.resources[resource_id]
    path = catalog.locate(resource_id)
    if resource.get("format") == "training-tiff":
        return {
            "hdus": [
                {
                    "index": 0,
                    "shape": resource["shape"],
                    "wcs": False,
                    "unit": resource["unit"],
                    "header": [
                        [key, str(resource[key]), ""]
                        for key in ("bbox_xywh", "frame", "operation", "source_shape", "sha256")
                    ],
                }
            ],
            "sha256": resource["sha256"],
        }
    if resource.get("format") != "fits":
        return {
            "hdus": [
                {
                    "index": 0,
                    "shape": resource["shape"],
                    "dtype": resource["dtype"],
                    "header": [],
                    "unit": None,
                    "wcs": False,
                }
            ],
            "sha256": resource["sha256"],
        }
    with fits.open(path, memmap=True) as hdus:
        records = []
        for index, hdu in enumerate(hdus):
            header = hdu.header
            shape = [header.get(f"NAXIS{i}", 0) for i in range(header.get("NAXIS", 0), 0, -1)]
            if header.get("XTENSION", "IMAGE").strip() not in {"IMAGE", "PRIMARY"}:
                shape = []
            wcs = WCS(header).celestial if len(shape) >= 2 else None
            records.append(
                {
                    "index": index,
                    "name": hdu.name,
                    "shape": shape,
                    "unit": header.get("BUNIT"),
                    "wcs": bool(wcs and wcs.has_celestial),
                    "footprint_deg": (
                        wcs.calc_footprint(axes=(shape[-1], shape[-2])).tolist()
                        if wcs and wcs.has_celestial
                        else None
                    ),
                    "header": [
                        [card.keyword, str(card.value), card.comment] for card in header.cards
                    ],
                }
            )
    return {"hdus": records, "sha256": resource["sha256"]}


class ImageStore:
    def __init__(self, catalog, cache_bytes=256 * 1024**2):
        self.catalog = catalog
        self.cache = OrderedDict()
        self.cache_bytes = cache_bytes
        self.used = 0
        self.lock = threading.RLock()
        self.hits = 0
        self.misses = 0

    def _read(self, resource_id, hdu, plane, operation):
        resource = self.catalog.resources[resource_id]
        path = self.catalog.locate(resource_id)
        if resource.get("format") == "training-tiff":
            from .training import read_training_image

            if hdu != 0 or plane != 0:
                raise ValueError("A training view is one selected 2D plane")
            return read_training_image(path, resource, operation)
        if resource.get("format") == "fits":
            with fits.open(path, memmap=True, lazy_load_hdus=True) as hdus:
                selected = hdus[hdu]
                shape = selected.shape
                if len(shape) not in (2, 3):
                    raise ValueError("Select a 2D image HDU or a plane of a 3D image HDU")
                selector = (plane,) if len(shape) == 3 else ()
                if selector and not 0 <= plane < shape[0]:
                    raise ValueError("Plane out of range")
                scaled = (
                    selected.header.get("BSCALE", 1) != 1
                    or selected.header.get("BZERO", 0) != 0
                    or "BLANK" in selected.header
                )
                if not scaled and not isinstance(selected, fits.CompImageHDU):
                    # Slice a mapped array rather than issuing one file read per sampled row.
                    array = selected.data
                    return operation(
                        lambda slices: array[selector + slices], shape[-2:], selected.header
                    )
            # Scaled integer / compressed FITS require Astropy's section decoder.
            with fits.open(path, memmap=False, lazy_load_hdus=True) as hdus:
                selected = hdus[hdu]
                return operation(
                    lambda slices: selected.section[selector + slices], shape[-2:], selected.header
                )
        dtype = {"little-endian-float32": "<f4", "little-endian-int32": "<i4"}[resource["dtype"]]
        array = np.memmap(path, mode="r", dtype=dtype, shape=tuple(resource["shape"]))
        return operation(lambda slices: array[slices], array.shape, None)

    def tile(self, request):
        resource_id = request["resource"]
        resource = self.catalog.resources[resource_id]
        if resource.get("format") == "training-tiff":
            stat = self.catalog.locate(resource_id).stat()
            if (
                stat.st_size != resource["source_size"]
                or stat.st_mtime_ns != resource["source_mtime_ns"]
            ):
                raise ValueError("Training asset changed after registration")
        hdu, plane = int(request.get("hdu", 0)), int(request.get("plane", 0))
        level = int(request.get("level", 0))
        if not 0 <= level <= 16:
            raise ValueError("Invalid pyramid level")
        box = tuple(int(value) for value in request["box"])
        if len(box) != 4:
            raise ValueError("box must be [x,y,width,height], in native zero-based pixels")
        key = (resource_id, hdu, plane, level, box)
        with self.lock:
            if key in self.cache:
                self.hits += 1
                self.cache.move_to_end(key)
                return self.cache[key]
        stride = 2**level

        def extract(read, shape, header):
            x, y, width, height = box
            if (
                min(x, y) < 0
                or min(width, height) <= 0
                or x + width > shape[1]
                or y + height > shape[0]
            ):
                raise ValueError("Tile outside image")
            if ((width + stride - 1) // stride) * ((height + stride - 1) // stride) > 1024**2:
                raise ValueError("Tile exceeds 1M pixels; choose a coarser level")
            array = read((slice(y, y + height, stride), slice(x, x + width, stride)))
            if array.dtype.kind not in "iuf":
                raise ValueError("Unsupported pixel dtype")
            return encode(
                array,
                {
                    "resource": resource_id,
                    "hdu": hdu,
                    "plane": plane,
                    "box": list(box),
                    "level": level,
                    "stride": stride,
                    "sampling": "native pixels" if not level else "nearest subsample; display only",
                    "unit": header.get("BUNIT") if header is not None else None,
                },
            )

        block = self._read(resource_id, hdu, plane, extract)
        with self.lock:
            self.misses += 1
            if key not in self.cache:
                self.cache[key] = block
                self.used += len(block)
            while self.used > self.cache_bytes and self.cache:
                _, old = self.cache.popitem(last=False)
                self.used -= len(old)
        return block

    def pixel(self, resource_id, x, y, hdu=0, plane=0):
        def extract(read, shape, header):
            if not (0 <= x < shape[1] and 0 <= y < shape[0]):
                raise ValueError("Pixel outside image")
            value = float(read((slice(y, y + 1), slice(x, x + 1)))[0, 0])
            sky = None
            if header is not None:
                wcs = WCS(header).celestial
                if wcs.has_celestial:
                    sky = [float(item) for item in wcs.all_pix2world([[x, y]], 0)[0]]
            return {
                "x": x,
                "y": y,
                "value": value if np.isfinite(value) else None,
                "finite": bool(np.isfinite(value)),
                "sky_deg": sky,
            }

        return self._read(resource_id, hdu, plane, extract)
