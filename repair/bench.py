"""Bench-side single-cell repair actions.

The bench keeps its own paper tables, loaded when it starts with
``serve --repair-fixtures``.  Each action is accepted only while the carried
permit still covers the paper's actual behaviour and the reading matches a
registered condition, so the bench never needs the order counter once the
permit has been carried in.
"""
from bench.intake import get_local_intake
from paper_fixture import FixtureConflict, PaperTable
from proof.palette import Palette
from repair.model import (
    ACTION_ORDER, Sim, decode_permit, filter_belief, next_actions, parse_state, state_key,
)
from workshop import atomic, conflict, dumps, identifier, invalid, loads, object_fields


ACTION_REQUEST_FIELDS = ('permit', 'paper_id', 'operation_id', 'action')


def init_repair_bench(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS repair_tables (
            paper_id TEXT PRIMARY KEY,
            table_body TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS repair_permits (
            repair_id TEXT PRIMARY KEY,
            paper_id TEXT NOT NULL UNIQUE,
            permit TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS repair_facts (
            fact_no INTEGER PRIMARY KEY,
            repair_id TEXT NOT NULL,
            operation_id TEXT NOT NULL,
            action TEXT NOT NULL,
            face_color TEXT,
            cover_edge INTEGER NOT NULL,
            corner_mark TEXT,
            belief TEXT NOT NULL,
            complete INTEGER NOT NULL,
            UNIQUE(repair_id, operation_id)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS repair_receipts (
            repair_id TEXT PRIMARY KEY,
            body TEXT NOT NULL
        )
    ''')


def load_repair_fixtures(raw):
    if not isinstance(raw, dict) or 'papers' not in raw:
        raise invalid('repair fixtures must contain a papers object')
    papers = raw['papers']
    if not isinstance(papers, dict):
        raise invalid('repair fixtures papers must be an object keyed by paper_id')
    configs = {}
    for paper_id, config in papers.items():
        identifier(paper_id, 'paper_id')
        object_fields(config, 'base_color', 'top_color', 'artwork_layer', 'mark', 'cover_color')
        PaperTable(**config)
        configs[paper_id] = dict(config)
    return configs


def _belief_payload(sims):
    return [sim.to_payload() for sim in sims]


def belief_from_payload(payload, palette_names):
    palette = Palette(tuple(palette_names))
    return frozenset(
        Sim(parse_state(raw['state'], palette), raw['peeled'], raw['sealed'], raw['tested'])
        for raw in payload
    )


def _belief_json(belief):
    return _belief_payload(sorted(belief, key=lambda sim: state_key(sim.state)))


def _load_table(db, fixtures, paper_id):
    row = db.execute('SELECT table_body FROM repair_tables WHERE paper_id = ?', (paper_id,)).fetchone()
    if row is not None:
        return PaperTable.restore(loads(row[0]))
    config = fixtures.get(paper_id)
    if config is None:
        return None
    table = PaperTable(**config)
    db.execute('INSERT INTO repair_tables (paper_id, table_body) VALUES (?, ?)', (
        paper_id, dumps(table.snapshot()),
    ))
    return table


def _saved_fact(db, repair_id, operation_id):
    return db.execute('''
        SELECT action, face_color, cover_edge, corner_mark, belief, complete
        FROM repair_facts WHERE repair_id = ? AND operation_id = ?
    ''', (repair_id, operation_id)).fetchone()


def _permit_body(db, repair_id):
    row = db.execute('SELECT permit FROM repair_permits WHERE repair_id = ?', (repair_id,)).fetchone()
    return row[0] if row else None


def _current_belief(db, permit):
    row = db.execute('''
        SELECT belief FROM repair_facts WHERE repair_id = ? ORDER BY fact_no DESC LIMIT 1
    ''', (permit.repair_id,)).fetchone()
    if row is None:
        return frozenset(Sim(state) for state in permit.states)
    return belief_from_payload(loads(row[0]), permit.palette)


def _ordered_steps(db, repair_id):
    rows = db.execute('''
        SELECT operation_id, action, face_color, cover_edge, corner_mark
        FROM repair_facts WHERE repair_id = ? ORDER BY fact_no
    ''', (repair_id,))
    return [
        {
            'operation_id': operation_id,
            'action': action,
            'face': {'color': color, 'cover_edge': bool(edge)},
            'corner_mark': mark,
        }
        for operation_id, action, color, edge, mark in rows
    ]


def _build_receipt(db, permit):
    return {
        'receipt_id': f'repair-{permit.repair_id}',
        'repair_id': permit.repair_id,
        'paper_id': permit.paper_id,
        'order_id': permit.order_id,
        'edition_id': permit.edition_id,
        'cell': permit.cell.to_json(),
        'steps': _ordered_steps(db, permit.repair_id),
    }


def _complete_response(db, permit, step, belief):
    if all(sim.complete(permit.target_color, permit.allow_cover_edge) for sim in belief):
        receipt = _build_receipt(db, permit)
        db.execute('INSERT OR IGNORE INTO repair_receipts (repair_id, body) VALUES (?, ?)', (
            permit.repair_id, dumps(receipt),
        ))
        stored = db.execute('SELECT body FROM repair_receipts WHERE repair_id = ?', (permit.repair_id,)).fetchone()
        return {'step': step, 'next_actions': [], 'complete': True, 'receipt': loads(stored[0])}
    remaining = next_actions(belief, permit.target_color, permit.allow_cover_edge)
    if not remaining:
        raise conflict('the bench reading leaves no route to the frozen target')
    return {'step': step, 'next_actions': remaining, 'complete': False, 'receipt': None}


def perform_action(db, fixtures, raw):
    object_fields(raw, *ACTION_REQUEST_FIELDS)
    paper_id = identifier(raw['paper_id'], 'paper_id')
    operation_id = identifier(raw['operation_id'], 'operation_id')
    action = raw['action']
    if action not in ACTION_ORDER:
        raise invalid('action must be probe, peel or cover')
    with atomic(db):
        permit_json = raw['permit']
        permit = decode_permit(permit_json)
        if permit.paper_id != paper_id:
            raise conflict('physical paper does not match the repair permit')
        intake = get_local_intake(db, permit.order_id)
        if intake is None or intake.packet.paper_id != paper_id:
            raise conflict('paper has not been picked up at this bench under its original order')

        permit_body = dumps(permit.to_json())
        saved = _saved_fact(db, permit.repair_id, operation_id)
        if saved is not None:
            saved_action, color, edge, mark, belief_payload, complete = saved
            if saved_action != action:
                raise conflict('operation_id already denotes a different repair action')
            if _permit_body(db, permit.repair_id) != permit_body:
                raise conflict('repair permit differs from the one first accepted here')
            step = {
                'operation_id': operation_id, 'action': saved_action,
                'face': {'color': color, 'cover_edge': bool(edge)}, 'corner_mark': mark,
            }
            if complete:
                stored = db.execute(
                    'SELECT body FROM repair_receipts WHERE repair_id = ?', (permit.repair_id,)
                ).fetchone()
                return {'step': step, 'next_actions': [], 'complete': True, 'receipt': loads(stored[0])}
            belief = belief_from_payload(loads(belief_payload), permit.palette)
            return {
                'step': step,
                'next_actions': next_actions(belief, permit.target_color, permit.allow_cover_edge),
                'complete': False, 'receipt': None,
            }

        if db.execute('SELECT 1 FROM repair_receipts WHERE repair_id = ?', (permit.repair_id,)).fetchone():
            raise conflict('repair order is already complete')
        stored_permit = _permit_body(db, permit.repair_id)
        if stored_permit is not None and stored_permit != permit_body:
            raise conflict('repair_id was already accepted with a different permit')
        if stored_permit is None:
            holder = db.execute('SELECT repair_id FROM repair_permits WHERE paper_id = ?', (paper_id,)).fetchone()
            if holder is not None:
                raise conflict('paper is already held by another repair order')
            db.execute('INSERT INTO repair_permits (repair_id, paper_id, permit) VALUES (?, ?, ?)', (
                permit.repair_id, paper_id, permit_body,
            ))

        table = _load_table(db, fixtures, paper_id)
        if table is None:
            raise conflict('this bench holds no repair paper for that number')
        belief = _current_belief(db, permit)
        if action not in next_actions(belief, permit.target_color, permit.allow_cover_edge):
            raise conflict('action is not allowed by the repair permit at this point')
        try:
            reading = table.apply(action)
        except FixtureConflict as error:
            raise conflict(str(error)) from error
        if not table.artwork_intact_for_test():
            raise conflict('the action would remove the original artwork')
        narrowed = filter_belief(belief, action, reading.face.color, reading.face.cover_edge, reading.corner_mark)
        if not narrowed:
            raise conflict('the bench reading does not match any registered paper condition')
        complete = all(sim.complete(permit.target_color, permit.allow_cover_edge) for sim in narrowed)
        cursor = db.execute('''
            INSERT INTO repair_facts
                (repair_id, operation_id, action, face_color, cover_edge, corner_mark, belief, complete)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            permit.repair_id, operation_id, action, reading.face.color,
            1 if reading.face.cover_edge else 0, reading.corner_mark,
            dumps(_belief_json(narrowed)), 1 if complete else 0,
        ))
        db.execute('UPDATE repair_tables SET table_body = ? WHERE paper_id = ?', (
            dumps(table.snapshot()), paper_id,
        ))
        step = {
            'operation_id': operation_id, 'action': action,
            'face': {'color': reading.face.color, 'cover_edge': reading.face.cover_edge},
            'corner_mark': reading.corner_mark,
        }
        return _complete_response(db, permit, step, narrowed)


def lookup_repair(db, repair_id):
    row = db.execute('SELECT body FROM repair_receipts WHERE repair_id = ?', (repair_id,)).fetchone()
    if row is not None:
        return {'status': 'repaired', 'receipt': loads(row[0])}
    permit_body = _permit_body(db, repair_id)
    if permit_body is None:
        return None
    return {
        'status': 'pending',
        'permit': loads(permit_body),
        'steps': _ordered_steps(db, repair_id),
    }
