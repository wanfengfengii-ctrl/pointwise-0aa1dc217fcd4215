from bench.intake import get_local_intake
from bench.receipts import PressReceipt, get_press_receipt, save_press_receipt
from bench.surfaces import normalize_press_cells
from proof.palette import validate_color
from workshop import atomic, conflict, identifier, object_fields


def record_impression(db, raw):
    object_fields(raw, 'order_id', 'operation_id', 'cells')
    order_id = identifier(raw['order_id'], 'order_id')
    operation_id = identifier(raw['operation_id'], 'operation_id')
    with atomic(db):
        intake = get_local_intake(db, order_id)
        if intake is None:
            raise conflict('order has not been picked up at this bench')
        actual = normalize_press_cells(raw['cells'])
        packet = intake.packet
        receipt = PressReceipt(operation_id, order_id, packet.paper_id, packet.edition_id, actual)
        saved = get_press_receipt(db, operation_id)
        if saved is not None:
            if saved != receipt:
                raise conflict('operation_id already denotes a different impression')
            return saved
        for _, layers in actual.applications:
            for color in layers:
                validate_color(color, packet.palette)
        return save_press_receipt(db, receipt)
