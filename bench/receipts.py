from dataclasses import dataclass

from bench.surfaces import PressSurface, normalize_press_cells
from proof.palette import validate_color
from proof.regions import encode_cell_entries, parse_cell_entries
from workshop import atomic, dumps, identifier, invalid, loads, object_fields


@dataclass(frozen=True)
class PressReceipt:
    operation_id: str
    order_id: str
    paper_id: str
    edition_id: str
    actual: PressSurface

    @property
    def receipt_id(self):
        return f'press-{self.operation_id}'

    def to_json(self):
        return {
            'receipt_id': self.receipt_id,
            'operation_id': self.operation_id,
            'order_id': self.order_id,
            'paper_id': self.paper_id,
            'edition_id': self.edition_id,
            'cells': self.actual.cells_json(),
            'surface': encode_cell_entries(self.actual.face),
        }


def init_press_receipts(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS press_facts (
            fact_no INTEGER PRIMARY KEY,
            operation_id TEXT NOT NULL,
            order_id TEXT NOT NULL REFERENCES bench_intakes(order_id),
            cells TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS press_receipts (
            operation_id TEXT PRIMARY KEY,
            fact_no INTEGER NOT NULL UNIQUE REFERENCES press_facts(fact_no),
            paper_id TEXT NOT NULL,
            edition_id TEXT NOT NULL
        )
    ''')


def save_press_receipt(db, receipt):
    with atomic(db):
        cursor = db.execute('''
            INSERT INTO press_facts (operation_id, order_id, cells) VALUES (?, ?, ?)
        ''', (receipt.operation_id, receipt.order_id, dumps(receipt.actual.cells_json())))
        db.execute('INSERT INTO press_receipts VALUES (?, ?, ?, ?)', (
            receipt.operation_id, cursor.lastrowid, receipt.paper_id, receipt.edition_id
        ))
    return receipt


def get_press_receipt(db, operation_id):
    row = db.execute('''
        SELECT f.order_id, r.paper_id, r.edition_id, f.cells
        FROM press_receipts r JOIN press_facts f ON r.fact_no = f.fact_no
        WHERE r.operation_id = ?
    ''', (operation_id,)).fetchone()
    if row is None:
        return None
    order_id, paper_id, edition_id, cells = row
    return PressReceipt(operation_id, order_id, paper_id, edition_id, normalize_press_cells(loads(cells)))


def decode_press_receipt(raw):
    fields = ('operation_id', 'order_id', 'paper_id', 'edition_id')
    object_fields(raw, 'receipt_id', *fields, 'cells', 'surface')
    identity = [identifier(raw[field], field) for field in fields]
    receipt = PressReceipt(*identity, normalize_press_cells(raw['cells']))
    stated_face = parse_cell_entries(raw['surface'], 'surface', 'color', validate_color)
    if raw['receipt_id'] != receipt.receipt_id or stated_face != receipt.actual.face:
        raise invalid('press receipt identifier or surface does not match the recorded operation')
    return receipt
