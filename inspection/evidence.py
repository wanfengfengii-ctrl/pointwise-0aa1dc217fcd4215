from dataclasses import dataclass

from bench.receipts import PressReceipt, decode_press_receipt
from orders.issue import get_order_for_paper
from proof.palette import validate_color
from workshop import atomic, conflict, dumps, loads


@dataclass(frozen=True)
class ReceivedEvidence:
    receipt: PressReceipt


def init_evidence(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS press_evidence (
            receipt_id TEXT PRIMARY KEY,
            paper_id TEXT NOT NULL REFERENCES papers(paper_id),
            body TEXT NOT NULL
        )
    ''')


def get_received_evidence(db, receipt_id):
    row = db.execute('SELECT body FROM press_evidence WHERE receipt_id = ?', (receipt_id,)).fetchone()
    return ReceivedEvidence(decode_press_receipt(loads(row[0]))) if row else None


def receive_press_evidence(db, paper_id, raw):
    receipt = decode_press_receipt(raw)
    with atomic(db):
        order = get_order_for_paper(db, paper_id)
        if order is None:
            raise conflict('paper has no original production order')
        packet = order.packet
        if (receipt.paper_id, receipt.order_id, receipt.edition_id) != (
            packet.paper_id, packet.order_id, packet.edition_id
        ):
            raise conflict('press receipt is for a different paper, order or edition')
        for _, layers in receipt.actual.applications:
            for color in layers:
                validate_color(color, packet.palette)
        evidence = ReceivedEvidence(receipt)
        saved = get_received_evidence(db, receipt.receipt_id)
        if saved is not None:
            if saved != evidence:
                raise conflict('press receipt identifier already has different evidence')
            return saved
        db.execute('INSERT INTO press_evidence VALUES (?, ?, ?)', (
            receipt.receipt_id, paper_id, dumps(receipt.to_json())
        ))
        return evidence
