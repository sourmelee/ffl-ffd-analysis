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


def test_tier_b_indirect_forms_are_described():
    assert described(bytes.fromhex("0402000300 0c0001".replace(" ", "")))
    assert described(bytes.fromhex("070100000000"))
    assert described(bytes.fromhex("080300000001"))
    assert described(bytes.fromhex("35010004"))
    assert described(bytes.fromhex("66000300000001"))
    assert layout_for(bytes.fromhex("0402000300")) is None          # wrong length
    variant = layout_for(bytes.fromhex("080300000001"))
    fields = {f.name: f for f in variant.fields}
    assert fields["Item indirect"].read(b"\x08\x03") == 1
    assert fields["Count indirect"].read(b"\x08\x03") == 1
    assert fields["Item indirect"].controls == "Item"


def test_repeated_items_expand_and_must_fit_the_count():
    assert described(bytes.fromhex("6806040000"))                   # no commands
    packet = bytes.fromhex("680c04040186")
    variant = layout_for(packet)
    names = [f.name for f in variant.fields_for(packet)]
    assert names[-1] == "Command 1" and variant.fields_for(packet)[-1].offset == 5
    assert layout_for(bytes.fromhex("680c0404028687")) is not None
    assert layout_for(bytes.fromhex("680c04040286")) is None        # count says 2, one byte follows
    assert layout_for(bytes.fromhex("680c04")) is None               # no count byte


def test_repeat_needs_a_count_field():
    from ffd.events.layouts import Repeat
    with pytest.raises(ValueError, match="count field"):
        check_variant(Variant(2, (OperandField("N", 1, 1),), repeat=Repeat(1, 1, (OperandField("X", 0, 1),))))
    with pytest.raises(ValueError, match="without repeated"):
        check_variant(Variant(2, (OperandField("N", 1, 1, "count"),)))
    with pytest.raises(ValueError, match="bits unnamed"):
        check_variant(Variant(2, (OperandField("Low", 1, 1, bit_mask=0x0F),)))


def test_tier_c_branches():
    variant = layout_for(bytes.fromhex("3f0002"))
    assert variant.fields[0].role == "block"
    packet = bytes.fromhex("4002000a0003")
    fields = layout_for(packet).fields_for(packet)
    assert [(f.name, f.offset, f.read(packet)) for f in fields[1:]] == [("Block 1", 2, 10), ("Block 2", 4, 3)]
    assert layout_for(bytes.fromhex("4002000a")) is None


def test_optional_bytes_follow_the_presence_bits():
    packet = bytes.fromhex("7a0002221801" "80" "05")      # alpha only
    variant = layout_for(packet)
    assert [f.name for f in variant.fields_for(packet)][-1] == "Alpha"
    assert variant.fields_for(packet)[-1].offset == 7
    two = bytes.fromhex("7a000222180009" "03" "07")       # pattern + look direction
    assert [(f.name, f.offset) for f in layout_for(two).fields_for(two)[-2:]] == [("Pattern", 7), ("Look direction", 8)]
    assert layout_for(bytes.fromhex("7a0002221800" "09" "03")) is None   # one byte missing
    assert described(bytes.fromhex("7a00022218" "0000"))


def test_actor_teleport_and_sprite_layouts():
    assert described(bytes.fromhex("200f0005010a0b0200"))
    assert described(bytes.fromhex("5a0008000301130000"))
    assert layout_for(bytes.fromhex("200f0005010a0b02")) is None


def test_map_and_screen_layouts():
    assert layout_for(bytes.fromhex("02000000")).fields[1].role == "unread"
    assert layout_for(bytes.fromhex("02010012")).fields[1].name == "Name ID"
    for hexstr in ("2f0101000000010000000a0003", "270680808000060101010100", "4328001e01", "6400200100"):
        assert described(bytes.fromhex(hexstr)), hexstr


def test_advisory_fmt_agrees_with_the_layout_length():
    """The pretty-printing fmt covers exactly a fixed variant, or a prefix ending in '*'."""
    size = {"B": 1, "b": 1, ".": 1, "W": 2, "w": 2, "L": 4, "l": 4}
    for opcode, layout in LAYOUTS.items():
        fmt = EVENT_SCRIPT_OPCODES[opcode]["fmt"]
        lengths = {v.length - 1 for v in layout.variants}
        variable = any(v.repeat is not None or v.optional is not None for v in layout.variants)
        prefix = sum(size[c] for c in fmt.replace("*", ""))
        if "*" in fmt:
            assert prefix <= min(lengths), hex(opcode)
        else:
            assert not variable and prefix in lengths, (hex(opcode), fmt, sorted(lengths))
