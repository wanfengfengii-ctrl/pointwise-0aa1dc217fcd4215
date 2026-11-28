from dataclasses import dataclass


@dataclass(frozen=True)
class DeliveryReceipt:
    delivery_no: int
    paper_id: str
    class_id: str
    inspection_id: str
    edition_id: str

    def to_json(self):
        return {
            'delivery_id': f'D-{self.delivery_no}',
            'paper_id': self.paper_id,
            'class_id': self.class_id,
            'inspection_id': self.inspection_id,
            'edition_id': self.edition_id,
        }


def init_receipt_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS deliveries (
            delivery_no INTEGER PRIMARY KEY,
            paper_id TEXT NOT NULL UNIQUE REFERENCES papers(paper_id),
            class_id TEXT NOT NULL REFERENCES classes(class_id),
            inspection_id TEXT NOT NULL REFERENCES inspections(inspection_id),
            edition_id TEXT NOT NULL REFERENCES editions(edition_id)
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS deliveries_by_class ON deliveries(class_id, delivery_no)')


def get_delivery_by_paper(db, paper_id):
    row = db.execute('''
        SELECT delivery_no, paper_id, class_id, inspection_id, edition_id
        FROM deliveries WHERE paper_id = ?
    ''', (paper_id,)).fetchone()
    return DeliveryReceipt(*row) if row else None


def save_first_delivery(db, paper_id, class_id, inspection_id, edition_id):
    db.execute('''
        INSERT INTO deliveries (paper_id, class_id, inspection_id, edition_id) VALUES (?, ?, ?, ?)
        ON CONFLICT(paper_id) DO NOTHING
    ''', (paper_id, class_id, inspection_id, edition_id))
    return get_delivery_by_paper(db, paper_id)


def list_deliveries_by_class(db, class_id):
    rows = db.execute('''
        SELECT delivery_no, paper_id, class_id, inspection_id, edition_id
        FROM deliveries WHERE class_id = ? ORDER BY delivery_no
    ''', (class_id,))
    return [DeliveryReceipt(*row) for row in rows]
