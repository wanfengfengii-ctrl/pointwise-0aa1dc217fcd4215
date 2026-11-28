from delivery.receipt_store import save_first_delivery
from inspection.results import get_inspection
from orders.papers import get_paper
from workshop import atomic, conflict, identifier, object_fields


def release_paper(db, raw):
    object_fields(raw, 'paper_id', 'inspection_id')
    paper_id = identifier(raw['paper_id'], 'paper_id')
    inspection_id = identifier(raw['inspection_id'], 'inspection_id')
    with atomic(db):
        result = get_inspection(db, inspection_id)
        if result is None or result.paper_id != paper_id or result.status != 'passed':
            raise conflict('delivery requires an accepted inspection for this paper')
        paper = get_paper(db, paper_id)
        return save_first_delivery(db, paper_id, paper.class_id, inspection_id, result.edition_id)
