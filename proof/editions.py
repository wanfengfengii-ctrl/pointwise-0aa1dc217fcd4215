from dataclasses import dataclass

from proof.artwork import Artwork, get_artwork, parse_artwork, save_artwork
from proof.composite import composite_surface
from proof.palette import Color, validate_color
from proof.regions import Cell, encode_cell_entries, parse_cell_entries
from workshop import atomic, conflict, dumps, identifier, loads, object_fields


@dataclass(frozen=True)
class Edition:
    edition_id: str
    artwork: Artwork
    surface: tuple[tuple[Cell, Color], ...]

    def to_json(self):
        return {
            'edition_id': self.edition_id,
            **self.artwork.to_json(),
            'surface': encode_cell_entries(self.surface),
        }


def init_editions(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS editions (
            edition_id TEXT PRIMARY KEY,
            revision_id TEXT NOT NULL REFERENCES artworks(revision_id),
            surface TEXT NOT NULL
        )
    ''')


def get_edition(db, edition_id):
    row = db.execute('''
        SELECT revision_id, surface FROM editions WHERE edition_id = ?
    ''', (edition_id,)).fetchone()
    if row is None:
        return None
    revision, raw_surface = row
    artwork = get_artwork(db, revision)
    surface = parse_cell_entries(
        loads(raw_surface), 'surface', 'color', lambda value: validate_color(value, artwork.palette)
    )
    return Edition(edition_id, artwork, surface)


def freeze_edition(db, raw):
    object_fields(raw, 'edition_id', 'revision_id', 'region', 'palette', 'layers')
    edition_id = identifier(raw['edition_id'], 'edition_id')
    artwork = parse_artwork({key: value for key, value in raw.items() if key != 'edition_id'})
    candidate = Edition(edition_id, artwork, composite_surface(artwork))
    with atomic(db):
        saved = get_edition(db, edition_id)
        if saved is not None:
            if candidate != saved:
                raise conflict('edition_id already denotes a different frozen proof')
            return saved
        save_artwork(db, artwork)
        db.execute('INSERT INTO editions VALUES (?, ?, ?)', (
            edition_id, artwork.revision_id, dumps(encode_cell_entries(candidate.surface))
        ))
        return candidate
