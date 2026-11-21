"""MoveScript 0x64 camera/map-option owner projection, original ARM verified.

This model covers selectors 0, 4, 5, 6 and 8. Other owners have known source
semantics but are outside this projection; a coverage error is not an RE unknown.
"""
SUPPORTED_SELECTORS = 0x171
OWNERS = ((0, 4, 'overhead'), (4, 0x800, 'save_menu'), (5, 0x100, 'camera_clamp'),
          (6, 0x200, 'minimap'), (8, 0x1000, 'camera_option'))


def set_map_camera_flags(state: dict, selectors: int, values: int) -> dict:
    selectors &= 0x3ff
    if selectors & ~SUPPORTED_SELECTORS:
        raise ValueError('Map flag selector requires an owner outside this model projection')
    out = dict(state)
    for index, flag, owner in OWNERS:
        if selectors & (1 << index):
            enabled = bool(values & flag)
            out['flags'] = ((out['flags'] & ~flag) | (flag if enabled else 0)) & 0xffffffff
            out[owner] = int(enabled) if owner == 'overhead' else enabled
    return out
