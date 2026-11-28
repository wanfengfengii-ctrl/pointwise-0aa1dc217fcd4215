from dataclasses import dataclass

from proof.palette import Color, Palette, validate_color, validate_palette
from proof.regions import (
    Cell, Region, encode_cell_entries, parse_cell_entries, parse_region,
    validate_cell_in_region,
)
from workshop import array, conflict, dumps, identifier, loads, object_fields


@dataclass(frozen=True)
class Artwork:
    revision_id: str
    region: Region
    palette: Palette
    layers: tuple[tuple[tuple[Cell, Color], ...], ...]

    def to_json(self):
        return {
            'revision_id': self.revision_id,
            'region': self.region.to_json(),
            'palette': self.palette.to_json(),
            'layers': [encode_cell_entries(layer) for layer in self.layers],
        }


def parse_artwork(raw):
    object_fields(raw, 'revision_id', 'region', 'palette', 'layers')
    revision_id = identifier(raw['revision_id'], 'revision_id')
    region = parse_region(raw['region'])
    palette = validate_palette(raw['palette'])
    layers = []
    for index, layer in enumerate(array(raw['layers'], 'layers')):
        entries = parse_cell_entries(
            layer, f'layers[{index}]', 'color', lambda value: validate_color(value, palette)
        )
        for cell, _ in entries:
            validate_cell_in_region(cell, region)
        layers.append(entries)
    return Artwork(revision_id, region, palette, tuple(layers))


def init_artworks(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS artworks (
            revision_id TEXT PRIMARY KEY,
            body TEXT NOT NULL
        )
    ''')


def get_artwork(db, revision_id):
    row = db.execute('SELECT body FROM artworks WHERE revision_id = ?', (revision_id,)).fetchone()
    return parse_artwork(loads(row[0])) if row else None


def save_artwork(db, artwork):
    db.execute('''
        INSERT INTO artworks (revision_id, body) VALUES (?, ?)
        ON CONFLICT(revision_id) DO NOTHING
    ''', (artwork.revision_id, dumps(artwork.to_json())))
    saved = get_artwork(db, artwork.revision_id)
    if saved != artwork:
        raise conflict('revision_id already denotes a different artwork')
    return saved
