from dataclasses import dataclass

from orders.pickup import PickupAck, PickupPacket, decode_pickup_ack, decode_pickup_packet
from workshop import atomic, conflict, dumps, identifier, loads, object_fields


@dataclass(frozen=True)
class BenchIntake:
    packet: PickupPacket
    ack: PickupAck


def init_intakes(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS bench_intakes (
            order_id TEXT PRIMARY KEY,
            paper_id TEXT NOT NULL UNIQUE,
            packet TEXT NOT NULL,
            ack TEXT NOT NULL
        )
    ''')


def get_local_intake(db, order_id):
    row = db.execute('''
        SELECT packet, ack FROM bench_intakes WHERE order_id = ?
    ''', (order_id,)).fetchone()
    if row is None:
        return None
    return BenchIntake(decode_pickup_packet(loads(row[0])), decode_pickup_ack(loads(row[1])))


def accept_pickup(db, raw):
    object_fields(raw, 'packet', 'paper_id')
    packet = decode_pickup_packet(raw['packet'])
    paper_id = identifier(raw['paper_id'], 'paper_id')
    if paper_id != packet.paper_id:
        raise conflict('physical paper does not match the original order')
    with atomic(db):
        saved = get_local_intake(db, packet.order_id)
        if saved is not None:
            if saved.packet != packet:
                raise conflict('this order_id was already received with a different packet')
            return saved
        existing = db.execute('SELECT order_id FROM bench_intakes WHERE paper_id = ?', (paper_id,)).fetchone()
        if existing is not None:
            raise conflict('paper was already received under a different order')
        ack = PickupAck(packet.order_id, paper_id, packet.edition_id)
        db.execute('INSERT INTO bench_intakes VALUES (?, ?, ?, ?)', (
            packet.order_id, paper_id, dumps(packet.to_json()), dumps(ack.to_json())
        ))
        return BenchIntake(packet, ack)
