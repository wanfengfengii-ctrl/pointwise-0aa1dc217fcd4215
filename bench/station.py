from pathlib import Path

from bench.intake import accept_pickup, init_intakes
from bench.pressing import record_impression
from bench.receipts import get_press_receipt, init_press_receipts
from repair.bench import (
    init_repair_bench, load_repair_fixtures, lookup_repair, perform_action,
)
from workshop import (
    atomic, conflict, database, identifier, json_server, loads, missing, run_server,
    service_parser,
)


def initialize_bench_station(db_path):
    with database(db_path) as db, atomic(db):
        init_intakes(db)
        init_press_receipts(db)
        init_repair_bench(db)


def dispatch_bench_request(db, method, path, raw=None, fixtures=None):
    fixtures = fixtures or {}
    if method == 'POST' and path == '/bench/pickups':
        return accept_pickup(db, raw).ack.to_json()
    if method == 'POST' and path == '/bench/impressions':
        return record_impression(db, raw).to_json()
    parts = path.split('/')
    if method == 'POST' and len(parts) == 5 and parts[:3] == ['', 'bench', 'repairs'] and parts[4] == 'actions':
        repair_id = identifier(parts[3], 'repair_id')
        body = raw
        permit = body.get('permit') if isinstance(body, dict) else None
        if not isinstance(permit, dict) or permit.get('repair_id') != repair_id:
            raise conflict('repair permit does not name this repair order')
        return perform_action(db, fixtures, body)
    match method, parts:
        case 'GET', ['', 'bench', 'impressions', operation_id]:
            receipt = get_press_receipt(db, identifier(operation_id, 'operation_id'))
            if receipt is None:
                raise missing('press operation is unknown')
            return receipt.to_json()
        case 'GET', ['', 'bench', 'repairs', repair_id]:
            record = lookup_repair(db, identifier(repair_id, 'repair_id'))
            if record is None:
                raise missing('repair order is unknown to this bench')
            return record
        case _:
            raise missing('unknown bench route')


def serve_bench_station(db_path, port=0, repair_fixtures=None):
    initialize_bench_station(db_path)
    fixtures = load_repair_fixtures(repair_fixtures) if repair_fixtures is not None else {}
    return json_server(db_path, lambda db, method, path, raw: dispatch_bench_request(
        db, method, path, raw, fixtures,
    ), port)


def main():
    parser, commands = service_parser('Offline press bench')
    commands.choices['serve'].add_argument('--repair-fixtures', type=Path, default=None)
    args = parser.parse_args()
    if args.command == 'init':
        initialize_bench_station(args.db)
    else:
        fixtures = loads(args.repair_fixtures.read_text(encoding='utf-8')) if args.repair_fixtures else None
        run_server(serve_bench_station(args.db, args.port, fixtures))


if __name__ == '__main__':
    main()
