from orders.issue import get_order
from orders.pickup import PickupAck, decode_pickup_ack
from workshop import atomic, conflict, dumps, loads


def init_pickup_acks(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS pickup_acks (
            order_id TEXT PRIMARY KEY REFERENCES paper_orders(order_id),
            body TEXT NOT NULL
        )
    ''')


def get_pickup_ack(db, order_id):
    row = db.execute('SELECT body FROM pickup_acks WHERE order_id = ?', (order_id,)).fetchone()
    return decode_pickup_ack(loads(row[0])) if row else None


def record_pickup_ack(db, order_id, raw):
    ack = decode_pickup_ack(raw)
    with atomic(db):
        order = get_order(db, order_id)
        if order is None:
            raise conflict('pickup acknowledgement has no matching original order')
        expected = PickupAck(order_id, order.packet.paper_id, order.packet.edition_id)
        if ack != expected:
            raise conflict('pickup acknowledgement refers to a different order, paper or edition')
        saved = get_pickup_ack(db, order_id)
        if saved is not None:
            return saved
        db.execute('INSERT INTO pickup_acks VALUES (?, ?)', (order_id, dumps(ack.to_json())))
        return ack
