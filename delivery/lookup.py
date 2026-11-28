from delivery.receipt_store import get_delivery_by_paper
from proof.editions import get_edition
from repair.delivery_gate import get_repair_receipt
from workshop import missing


def describe_delivery(db, receipt):
    edition = get_edition(db, receipt.edition_id)
    body = {'receipt': receipt.to_json(), 'edition': edition.to_json()}
    repair_receipt = get_repair_receipt(db, receipt.paper_id)
    if repair_receipt is not None:
        body['repair_receipt'] = repair_receipt
    return body


def lookup_delivery(db, paper_id):
    receipt = get_delivery_by_paper(db, paper_id)
    if receipt is None:
        raise missing('paper has no delivery receipt')
    return describe_delivery(db, receipt)
