"""Counter-side repair permits and close-out receipts.

The issuing counter freezes the target face, the permitted cover edge and every
registered paper condition, then refuses to issue unless each of those
conditions can be repaired using only readings the bench actually sees.  The
close-out counter replays the carried receipt through the same registered
belief and only accepts it when every surviving condition is intact and on
target.
"""
from dataclasses import dataclass

from orders.issue import get_order_for_paper
from proof.editions import get_edition
from proof.palette import Palette, validate_color
from proof.regions import parse_cell, validate_cell_in_region
from repair.model import (
    ACTION_ORDER, RECEIPT_FIELDS, Permit, decode_permit, filter_belief,
    next_actions, parse_states, solvable, step_reading, validate_shared_face,
)
from workshop import (
    array, atomic, conflict, dumps, identifier, loads, missing, object_fields, text,
)

PERMIT_REQUEST_FIELDS = ('repair_id', 'paper_id', 'edition_id', 'cell', 'allow_cover_edge', 'states')
RECEIPT_KEYS = ('receipt_id', 'repair_id', 'paper_id', 'order_id', 'edition_id', 'cell', 'steps')


@dataclass(frozen=True)
class RepairRecord:
    repair_id: str
    paper_id: str
    permit: Permit
    receipt: dict | None

    @property
    def status(self):
        return 'repaired' if self.receipt is not None else 'pending'

    def response(self):
        return {
            'repair_id': self.repair_id,
            'paper_id': self.paper_id,
            'edition_id': self.permit.edition_id,
            'status': self.status,
            'permit': self.permit.to_json(),
            'first_actions': self.permit.first_actions,
            'receipt': self.receipt,
        }


def init_repair_permits(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS repair_orders (
            repair_id TEXT PRIMARY KEY,
            paper_id TEXT NOT NULL UNIQUE REFERENCES papers(paper_id),
            order_id TEXT NOT NULL REFERENCES paper_orders(order_id),
            edition_id TEXT NOT NULL REFERENCES editions(edition_id),
            cell TEXT NOT NULL,
            permit TEXT NOT NULL,
            receipt TEXT
        )
    ''')


def _record_from_row(row):
    if row is None:
        return None
    repair_id, paper_id, permit_body, receipt_body = row
    return RepairRecord(
        repair_id, paper_id, decode_permit(loads(permit_body)),
        loads(receipt_body) if receipt_body else None,
    )


_SELECT = '''
    SELECT repair_id, paper_id, permit, receipt FROM repair_orders
'''


def get_repair_record(db, repair_id):
    return _record_from_row(db.execute(_SELECT + 'WHERE repair_id = ?', (repair_id,)).fetchone())


def get_repair_for_paper(db, paper_id):
    return _record_from_row(db.execute(_SELECT + 'WHERE paper_id = ?', (paper_id,)).fetchone())


def _paper_delivered(db, paper_id):
    has_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'deliveries'"
    ).fetchone()
    if has_table is None:
        return False
    return db.execute('SELECT 1 FROM deliveries WHERE paper_id = ?', (paper_id,)).fetchone() is not None


def _build_permit(db, raw):
    object_fields(raw, *PERMIT_REQUEST_FIELDS)
    repair_id = identifier(raw['repair_id'], 'repair_id')
    paper_id = identifier(raw['paper_id'], 'paper_id')
    edition_id = identifier(raw['edition_id'], 'edition_id')
    cell = parse_cell(raw['cell'])
    if type(raw['allow_cover_edge']) is not bool:
        raise invalid('allow_cover_edge must be a boolean')
    order = get_order_for_paper(db, paper_id)
    if order is None:
        raise conflict('repair requires a paper that carries an original order')
    packet = order.packet
    if packet.edition_id != edition_id:
        raise conflict('repair edition does not match the paper original order')
    edition = get_edition(db, edition_id)
    if edition is None:
        raise missing('edition is unknown')
    validate_cell_in_region(cell, edition.artwork.region)
    target = dict(edition.surface)[cell]
    states = parse_states(raw['states'], edition.artwork.palette)
    validate_shared_face(states, target)
    return Permit(
        repair_id, paper_id, packet.order_id, edition_id, cell, target,
        raw['allow_cover_edge'], edition.artwork.palette.names, states,
    )


def issue_repair(db, raw):
    with atomic(db):
        candidate = _build_permit(db, raw)
        saved = get_repair_record(db, candidate.repair_id)
        if saved is not None:
            if saved.permit != candidate:
                raise conflict('repair_id already denotes a different repair request')
            return saved.response()
        occupied = get_repair_for_paper(db, candidate.paper_id)
        if occupied is not None:
            raise conflict('paper already carries a repair order')
        if _paper_delivered(db, candidate.paper_id):
            raise conflict('paper has already been formally delivered')
        if not solvable(candidate.belief, candidate.target_color, candidate.allow_cover_edge):
            raise conflict('no visible-reading route repairs every registered paper condition')
        db.execute('''
            INSERT INTO repair_orders
                (repair_id, paper_id, order_id, edition_id, cell, permit)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            candidate.repair_id, candidate.paper_id, candidate.order_id,
            candidate.edition_id, dumps(candidate.cell.to_json()), dumps(candidate.to_json()),
        ))
        return RepairRecord(candidate.repair_id, candidate.paper_id, candidate, None).response()


def _canonical_receipt(raw):
    object_fields(raw, *RECEIPT_FIELDS)
    receipt_id = text(raw['receipt_id'], 'receipt_id')
    repair_id = identifier(raw['repair_id'], 'repair_id')
    paper_id = identifier(raw['paper_id'], 'paper_id')
    order_id = identifier(raw['order_id'], 'order_id')
    edition_id = identifier(raw['edition_id'], 'edition_id')
    cell = parse_cell(raw['cell'])
    steps = list(array(raw['steps'], 'steps'))
    return {
        'receipt_id': receipt_id, 'repair_id': repair_id, 'paper_id': paper_id,
        'order_id': order_id, 'edition_id': edition_id, 'cell': cell, 'steps': steps,
    }


def receipt_to_json(receipt):
    return {
        'receipt_id': receipt['receipt_id'],
        'repair_id': receipt['repair_id'],
        'paper_id': receipt['paper_id'],
        'order_id': receipt['order_id'],
        'edition_id': receipt['edition_id'],
        'cell': receipt['cell'].to_json(),
        'steps': receipt['steps'],
    }


def verify_steps(permit, steps):
    belief = permit.belief
    palette = Palette(permit.palette)
    for step in steps:
        action, color, edge, mark = step_reading(step)
        validate_color(color, palette)
        if action not in ACTION_ORDER:
            raise invalid('repair receipt contains an unknown action')
        if action == 'probe':
            if not isinstance(mark, str) or not mark.strip():
                raise conflict('a probe step must carry the test-corner mark it revealed')
        elif mark is not None:
            raise conflict('only a probe step can show a test-corner mark')
        if action not in next_actions(belief, permit.target_color, permit.allow_cover_edge):
            raise conflict('repair receipt contains a step the original permit does not allow')
        narrowed = filter_belief(belief, action, color, edge, mark)
        if not narrowed:
            raise conflict('repair receipt step does not match any registered paper condition')
        belief = narrowed
    if not steps:
        raise conflict('repair receipt has no performed step')
    if not all(sim.complete(permit.target_color, permit.allow_cover_edge) for sim in belief):
        raise conflict('repair receipt does not prove a finished repair on target')
    return belief


def receive_repair_receipt(db, paper_id, raw):
    receipt = _canonical_receipt(raw)
    with atomic(db):
        record = get_repair_record(db, receipt['repair_id'])
        if record is None:
            raise conflict('repair receipt has no matching repair order')
        permit = record.permit
        if record.paper_id != paper_id or receipt['paper_id'] != paper_id:
            raise conflict('repair receipt belongs to a different paper')
        if (receipt['order_id'], receipt['edition_id'], receipt['cell']) != (
            permit.order_id, permit.edition_id, permit.cell
        ):
            raise conflict('repair receipt does not match its original permit')
        verify_steps(permit, receipt['steps'])
        stored = receipt_to_json(receipt)
        if record.receipt is not None:
            if record.receipt != stored:
                raise conflict('repair order already carries a different finished receipt')
            return record.receipt
        db.execute('UPDATE repair_orders SET receipt = ? WHERE repair_id = ?', (
            dumps(stored), record.repair_id,
        ))
        return stored


def repair_status_for_paper(db, paper_id):
    return get_repair_for_paper(db, paper_id)
