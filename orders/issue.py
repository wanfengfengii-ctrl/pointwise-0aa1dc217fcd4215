from dataclasses import dataclass

from orders.papers import get_paper
from orders.pickup import PickupPacket, build_pickup_packet, decode_pickup_packet
from proof.editions import get_edition
from workshop import atomic, conflict, dumps, identifier, loads, missing, object_fields


@dataclass(frozen=True)
class PaperOrder:
    packet: PickupPacket

    def to_json(self):
        return self.packet.to_json()


def init_orders(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS paper_orders (
            order_id TEXT PRIMARY KEY,
            paper_id TEXT NOT NULL UNIQUE REFERENCES papers(paper_id),
            edition_id TEXT NOT NULL REFERENCES editions(edition_id),
            packet TEXT NOT NULL
        )
    ''')


def _decode_order(row):
    return PaperOrder(decode_pickup_packet(loads(row[0]))) if row else None


def get_order(db, order_id):
    row = db.execute('SELECT packet FROM paper_orders WHERE order_id = ?', (order_id,)).fetchone()
    return _decode_order(row)


def get_order_for_paper(db, paper_id):
    row = db.execute('SELECT packet FROM paper_orders WHERE paper_id = ?', (paper_id,)).fetchone()
    return _decode_order(row)


def issue_order(db, raw):
    object_fields(raw, 'order_id', 'paper_id', 'edition_id')
    order_id = identifier(raw['order_id'], 'order_id')
    paper_id = identifier(raw['paper_id'], 'paper_id')
    edition_id = identifier(raw['edition_id'], 'edition_id')
    with atomic(db):
        saved = get_order(db, order_id)
        if saved is not None:
            if (saved.packet.paper_id, saved.packet.edition_id) != (paper_id, edition_id):
                raise conflict('order_id already binds a different paper or edition')
            return saved
        paper = get_paper(db, paper_id)
        if paper is None:
            raise missing('paper is unknown')
        if get_order_for_paper(db, paper_id) is not None:
            raise conflict('paper already has a production order')
        edition = get_edition(db, edition_id)
        if edition is None:
            raise missing('edition is unknown')
        packet = build_pickup_packet(order_id, paper, edition)
        db.execute('INSERT INTO paper_orders VALUES (?, ?, ?, ?)', (
            order_id, paper_id, edition_id, dumps(packet.to_json())
        ))
        return PaperOrder(packet)
