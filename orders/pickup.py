from dataclasses import dataclass

from proof.palette import Color, Palette, validate_color, validate_palette
from proof.regions import Cell, Region, encode_cell_entries, parse_cell_entries, parse_region
from workshop import identifier, invalid, object_fields


@dataclass(frozen=True)
class PickupPacket:
    order_id: str
    paper_id: str
    class_id: str
    edition_id: str
    region: Region
    palette: Palette
    target: tuple[tuple[Cell, Color], ...]

    def to_json(self):
        return {
            'order_id': self.order_id,
            'paper_id': self.paper_id,
            'class_id': self.class_id,
            'edition_id': self.edition_id,
            'region': self.region.to_json(),
            'palette': self.palette.to_json(),
            'target': encode_cell_entries(self.target),
        }


@dataclass(frozen=True)
class PickupAck:
    order_id: str
    paper_id: str
    edition_id: str

    @property
    def ack_id(self):
        return f'pickup-{self.order_id}'

    def to_json(self):
        return {
            'ack_id': self.ack_id,
            'order_id': self.order_id,
            'paper_id': self.paper_id,
            'edition_id': self.edition_id,
        }


def build_pickup_packet(order_id, paper, edition):
    return PickupPacket(
        order_id, paper.paper_id, paper.class_id, edition.edition_id,
        edition.artwork.region, edition.artwork.palette, edition.surface,
    )


def decode_pickup_packet(raw):
    identity_fields = ('order_id', 'paper_id', 'class_id', 'edition_id')
    object_fields(raw, *identity_fields, 'region', 'palette', 'target')
    identity = [identifier(raw[field], field) for field in identity_fields]
    region = parse_region(raw['region'])
    palette = validate_palette(raw['palette'])
    target = parse_cell_entries(raw['target'], 'target', 'color', lambda v: validate_color(v, palette))
    if {cell for cell, _ in target} != region.cells:
        raise invalid('target must describe exactly the frozen region')
    return PickupPacket(*identity, region, palette, target)


def decode_pickup_ack(raw):
    fields = ('order_id', 'paper_id', 'edition_id')
    object_fields(raw, 'ack_id', *fields)
    ack = PickupAck(*(identifier(raw[field], field) for field in fields))
    if raw['ack_id'] != ack.ack_id:
        raise invalid('ack_id does not identify this pickup')
    return ack
