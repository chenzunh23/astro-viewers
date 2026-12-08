"""Per-source catalog photometry, using the same columns as preprocessing.

Only one source row is retained per cached result. No aperture measurement or
SNR is recomputed and the noisy/half-coadd pixels do not change catalog mags.
"""
from functools import lru_cache
from pathlib import Path
import math
import numpy as np
from astropy.io import fits


def flux_magnitude(flux):
    try:f=float(flux)
    except (TypeError,ValueError):return None
    return float(27.-2.5*math.log10(f)) if math.isfinite(f) and f>0 else None


def catalog_magnitude(value):
    try:m=float(value)
    except (TypeError,ValueError):return None
    # COSMOS catalog missing measurements include +/-99 and -999 sentinels.
    return m if math.isfinite(m) and -90.<m<90. else None


def empty_photometry(category,path=''):
    return dict(kron_mag=None,comparison_mag=None,
        comparison_label='SE++ mag' if category=='cosmos' else 'AP2 mag' if category.startswith('hsc') else 'AP2 / SE++ mag',
        catalog_match=False,source=str(path),kron_column=None,comparison_column=None,
        detection_only=category=='abell',note='')


@lru_cache(maxsize=256)
def cosmos_catalog_entry(path,sid):
    with fits.open(path,memmap=True) as h:
        table=h[1].data;rows=np.flatnonzero(np.asarray(table['id'])==sid)
        if not len(rows):return None
        row=int(rows[0]);names=set(table.names);mags={}
        for name in names:
            if name.startswith(('mag_auto_','mag_model_')):
                mags[name]=catalog_magnitude(table[name][row])
        return dict(tile=str(table['tile'][row]).strip(),segment=int(table['segment-id'][row]),mags=mags)


@lru_cache(maxsize=512)
def _catalog_photometry(category,path,sid,band):
    out=empty_photometry(category,path)
    if category=='cosmos':
        entry=cosmos_catalog_entry(path,sid)
        if entry is not None:
            k='mag_auto_'+band.lower();c='mag_model_'+band.lower()
            out.update(catalog_match=True,kron_mag=entry['mags'].get(k),comparison_mag=entry['mags'].get(c),kron_column=k,comparison_column=c)
        out['note']='COSMOS master catalog HDU 1：当前波段 MAG_AUTO（Kron）与 SE++ model 星等；没有重新测光。'
    else:
        with fits.open(path,memmap=True) as h:
            table=h[1].data;names=set(table.names);key='id' if category.startswith('hsc') else 'NUMBER'
            rows=np.flatnonzero(np.asarray(table[key])==sid)
            if len(rows):
                row=int(rows[0]);k='ext_photometryKron_KronFlux_instFlux' if category.startswith('hsc') else 'FLUX_AUTO';c='base_CircularApertureFlux_6_0_instFlux'
                out.update(catalog_match=True,kron_column=k,kron_mag=flux_magnitude(table[k][row]) if k in names else None)
                if category.startswith('hsc'):
                    out.update(comparison_column=c,comparison_mag=flux_magnitude(table[c][row]) if c in names else None)
        out['note']='完整 coadd 官方 meas：KronFlux 与 6 像素半径 AP2 通量，沿用预处理 ZP=27。' if category.startswith('hsc') else '检测星表 FLUX_AUTO，沿用预处理 ZP=27；属于检测图测光，非当前波段独立测光。该星表无 AP2 / SE++ mag。'
    if not out['catalog_match']:out['note']+=' 星表中找不到该源 ID（例如额外插入的 Gaia 中心）。'
    if out['kron_mag'] is None or out['comparison_mag'] is None:out['note']+=' 缺失、非有限值、无效通量或星表占位值显示 N/A。'
    return out


def source_photometry(frame,attrs,sid):
    category=frame['category']
    if category.startswith('hsc'):
        ref=Path(attrs.get('reference_fits',''));path=ref.with_name(ref.name.replace('calexp-','meas-'))
    else:path=Path(attrs.get('source_catalog') or attrs.get('reference_catalog') or '')
    if not path.is_file():
        out=empty_photometry(category,path);out['note']='原始测光星表不可用；星等显示 N/A。';return out
    try:return dict(_catalog_photometry(category,str(path),int(sid),frame['band']))
    except (OSError,KeyError,ValueError) as exc:
        out=empty_photometry(category,path);out['note']='星表测光读取失败：'+str(exc);return out


def photometry_title(p):
    def fmt(v):return 'N/A' if v is None else f'{v:.2f}'
    label='Kron mag [det]' if p.get('detection_only') else 'Kron mag'
    return f"{label}={fmt(p.get('kron_mag'))} | {p.get('comparison_label','AP2 / SE++ mag')}={fmt(p.get('comparison_mag'))}"
