from dataclasses import dataclass

from proof.palette import Color, validate_color
from proof.regions import Cell, encode_cell_entries, parse_cell_entries
from workshop import dumps, loads


@dataclass(frozen=True)
class Observation:
    inspection_id: str
    paper_id: str
    cells: tuple[tuple[Cell, Color], ...]

    def to_json(self):
        return encode_cell_entries(self.cells)


def normalize_observation(inspection_id, paper_id, raw, palette):
    cells = parse_cell_entries(raw, 'observations', 'color', lambda value: validate_color(value, palette))
    return Observation(inspection_id, paper_id, cells)


def init_observations(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS observations (
            inspection_id TEXT PRIMARY KEY,
            paper_id TEXT NOT NULL REFERENCES papers(paper_id),
            cells TEXT NOT NULL
        )
    ''')


def save_observation(db, observation):
    db.execute('INSERT INTO observations VALUES (?, ?, ?)', (
        observation.inspection_id, observation.paper_id, dumps(observation.to_json())
    ))


def get_observation(db, inspection_id):
    row = db.execute('SELECT paper_id, cells FROM observations WHERE inspection_id = ?', (inspection_id,)).fetchone()
    if row is None:
        return None
    paper_id, cells = row
    return normalize_observation(inspection_id, paper_id, loads(cells), None)
