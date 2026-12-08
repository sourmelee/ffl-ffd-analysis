"""Event operand layout spec (ffd.events.layouts)."""
import pytest

from ffd.events.layouts import (LAYOUTS, OperandField, Variant, check_variant, described, layout_for)
from ffd.events.opcodes import EVENT_SCRIPT_OPCODES


def test_every_layout_is_complete_and_named_consistently():
    for opcode, layout in LAYOUTS.items():
        assert layout.opcode == opcode
        assert EVENT_SCRIPT_OPCODES[opcode]["name"] == layout.name
        for variant in layout.variants:
            check_variant(variant)


def test_tier_a_packets_are_described_only_at_one_byte():
    for opcode in (0x57, 0x69, 0x31, 0x38, 0x37, 0x42, 0xAA, 0x54, 0x51, 0x6F):
        assert described(bytes([opcode]))
        assert layout_for(bytes([opcode, 0])) is None
    assert layout_for(b"") is None
    assert layout_for(b"\x50") is None              # no layout yet


def test_check_variant_rejects_gaps_overlaps_and_bad_bits():
    good = Variant(4, (OperandField("Mode", 1, 1, "mode"), OperandField("ID", 2, 2)))
    check_variant(good)
    with pytest.raises(ValueError, match="byte 3 is not named"):
        check_variant(Variant(4, (OperandField("Mode", 1, 1, "mode"), OperandField("ID", 2, 1))))
    with pytest.raises(ValueError, match="overlapping"):
        check_variant(Variant(3, (OperandField("A", 1, 2), OperandField("B", 2, 1))))
    with pytest.raises(ValueError, match="bits unnamed"):
        check_variant(Variant(2, (OperandField("Low", 1, 1, bit_mask=0x0F),
                                  OperandField("Mid", 1, 1, bit_mask=0x30))))
    check_variant(Variant(2, (OperandField("Low", 1, 1, bit_mask=0x0F), OperandField("High", 1, 1, bit_mask=0xF0))))
    with pytest.raises(ValueError, match="controls"):
        check_variant(Variant(2, (OperandField("Flag", 1, 1, "indirect", controls="Nope"),)))
    with pytest.raises(ValueError, match="outside"):
        check_variant(Variant(2, (OperandField("Wide", 1, 2),)))


def test_field_read_signed_and_bits():
    f = OperandField("Value", 1, 2, signed=True)
    assert f.read(b"\x00\xff\xfe") == -2
    assert OperandField("High", 1, 1, bit_mask=0xF0).read(b"\x00\xa5") == 0xA
