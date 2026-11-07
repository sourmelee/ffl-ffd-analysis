"""Reconstruct related shoreline cycles in the destination's Mobile palette."""
from __future__ import annotations

import numpy as np

from .recipe_materials import _cycle, _fit_mask, _mobile_grid, _shade, cell

SHADOW_LIGHT = {105: 54, 121: 76, 124: 51}


def _rgb(sheet, base):
    return _cycle(sheet, base, 32)[..., :3].astype(float)


def _shade_geometry(reference):
    wave, dark = (_rgb(reference, t) for t in (76, 215))
    masks = {t: _fit_mask(_rgb(reference, t), _rgb(reference, d), dark)[0]
             for t, d in SHADOW_LIGHT.items()}
    rgb, bank = (_rgb(reference, t) for t in (124, 51))
    wave_mix, wave_error = _fit_mask(rgb, wave, dark)
    _, bank_error = _fit_mask(rgb, bank, dark)
    wave_positions = wave_error[:2].mean(axis=(0, 3)) < bank_error[:2].mean(axis=(0, 3))
    masks[124] = np.where(wave_positions, wave_mix, masks[124])
    return masks, wave_positions


def _visible(sheet, tile):
    return cell(sheet, tile).getchannel("A").getbbox() is not None


def _corner_mask(mask, error):
    # Land obscures parts of the original Android shadow. Extend the nearest
    # measured water shade under the differently shaped Mobile shoreline.
    valid = _mobile_grid(error.mean(axis=(0, 3))) < 2.5
    mask = _mobile_grid(mask)
    x = np.arange(mask.shape[1])
    for row, measured in zip(mask, valid):
        if measured.any():
            row[:] = np.interp(x, x[measured], row[measured])
    return mask


def fill_shoreline(assembly, reference, geometry_reference, *, connected_shade=False):
    """Reuse the approved MC27 shapes and fit the destination colors with two phases."""
    native = assembly.sources[0]
    direct = {89: 12, 92: 28, 108: 25}
    if not _visible(native, 76):
        direct[76] = 38
    direct_errors = {}
    for base, donor in direct.items():
        a, b = (_cycle(reference, t, 32).astype(float) for t in (base, donor))
        error = float(np.abs(a-b).mean())
        if (error >= (2.5 if base == 108 else 1.0) or not np.array_equal(a[..., 3], b[..., 3])
                or any(_visible(native, base+i) or not _visible(native, donor+i) for i in range(3))):
            raise ValueError(f"Shoreline cycle {base} does not match its native donor {donor}.")
        for phase in range(3):
            assembly.copy(base+phase, 0, donor+phase)
        direct_errors[base] = {"native_cycle": donor, "android_rgba_mae": error}

    holds = {}
    for base in (0, 16, 64, 70):
        frames = _cycle(reference, base, 32)
        changed = [int(np.any(frame != frames[0], axis=2).sum()) for frame in frames]
        if max(changed) <= 24 and all(not _visible(native, base+i) for i in (1, 2)):
            for phase in (1, 2):
                assembly.copy(base+phase, 0, base)
            holds[base] = changed

    masks, wave_positions = _shade_geometry(geometry_reference)
    wave = _rgb(reference, 76)
    lights = {t: _rgb(reference, d) for t, d in SHADOW_LIGHT.items()}
    lights[124][:, wave_positions] = wave[:, wave_positions]
    targets = {t: _rgb(reference, t) for t in SHADOW_LIGHT}
    slopes, intercepts = [], []
    for channel in range(3):
        design, residuals = [], []
        for t, mask in masks.items():
            weight = np.broadcast_to(mask, (2, 32, 32))
            design.append(np.column_stack(((wave[:2, :, :, channel]*weight).ravel(), weight.ravel())))
            residuals.append((targets[t][:2, :, :, channel] - lights[t][:2, :, :, channel]*(1-weight)).ravel())
        slope, intercept = np.linalg.lstsq(np.concatenate(design), np.concatenate(residuals), rcond=None)[0]
        slopes.append(slope)
        intercepts.append(intercept)

    dark = wave * slopes + intercepts
    errors = {t: float(np.abs(lights[t][2] + (dark[2]-lights[t][2])*mask[:, :, None]-targets[t][2]).mean())
              for t, mask in masks.items()}
    baseline = assembly.image.copy()
    native_wave = _cycle(baseline, 76, 16)[..., :3].astype(float)
    android_center = wave[:2].mean(axis=(0, 1, 2))
    native_center = native_wave.mean(axis=(0, 1, 2))
    ratio = (android_center*slopes + intercepts) / android_center
    native_dark = np.clip(native_center*ratio + (native_wave-native_center)*slopes, 0, 255)
    use_wave = _mobile_grid(wave_positions) > .5
    if connected_shade:
        ref_wave, ref_dark = (_rgb(geometry_reference, t) for t in (76, 215))
        connected = {t: _mobile_grid(_fit_mask(_rgb(geometry_reference, t), ref_wave, ref_dark)[0])
                     for t in (32, 48)}
        bank_mask = _corner_mask(*_fit_mask(_rgb(geometry_reference, 51), ref_wave, ref_dark))
        bank = _cycle(baseline, 51, 16)
        # The verified CPK14 palette has blue water and a brown/green bank.
        water = ((bank[..., 2] > bank[..., 1]) & (bank[..., 3] > 0)).all(axis=0)
        bank_light = bank[..., :3].astype(float)
        bank_dark = np.clip(native_center*ratio + (bank_light-native_center)*slopes, 0, 255)
        wave_source = direct.get(76, 76)
    for levels in range(16, 1, -1):
        assembly.image = baseline.copy()
        for t, donor in SHADOW_LIGHT.items():
            if errors[t] >= 2 or any(_visible(baseline, t+i) for i in range(3)):
                continue
            frames = _cycle(baseline, donor, 16)
            if t == 124:
                frames[:, use_wave, :3] = native_wave[:, use_wave].astype(np.uint8)
            light = frames[..., :3].astype(float)
            frames[..., :3] = _shade(light, native_dark, _mobile_grid(masks[t]), levels)
            sources = sorted({direct.get(donor, donor), direct.get(76, 76)})
            for phase, frame in enumerate(frames):
                assembly.put(t+phase, frame, "Mobile shoreline with variant-specific shadow",
                             *((0, source+phase) for source in sources))
        if connected_shade:
            for t, mask in connected.items():
                frames = _cycle(baseline, t, 16)
                frames[..., :3] = _shade(native_wave, native_dark, mask, levels)
                for phase, frame in enumerate(frames):
                    assembly.put(t+phase, frame, "Mobile water with connected shoreline shadow", (0, wave_source+phase))
            frames = bank.copy()
            frames[:, water, :3] = _shade(bank_light, bank_dark, bank_mask, levels)[:, water]
            for phase, frame in enumerate(frames):
                assembly.put(51+phase, frame, "Native Mobile bank with connected water shadow",
                             (0, 51+phase), (0, wave_source+phase))
        if assembly.image.getcolors(256) is not None:
            return direct_errors, holds, errors, levels
    raise ValueError("Fitted shoreline exceeds the ICP palette limit")
