from bench.intake import accept_pickup, init_intakes
from bench.pressing import record_impression
from bench.receipts import get_press_receipt, init_press_receipts
from workshop import atomic, database, identifier, json_server, missing, run_server, service_parser


def initialize_bench_station(db_path):
    with database(db_path) as db, atomic(db):
        init_intakes(db)
        init_press_receipts(db)


def dispatch_bench_request(db, method, path, raw=None):
    if method == 'POST' and path == '/bench/pickups':
        return accept_pickup(db, raw).ack.to_json()
    if method == 'POST' and path == '/bench/impressions':
        return record_impression(db, raw).to_json()
    match method, path.split('/'):
        case 'GET', ['', 'bench', 'impressions', operation_id]:
            receipt = get_press_receipt(db, identifier(operation_id, 'operation_id'))
            if receipt is None:
                raise missing('press operation is unknown')
            return receipt.to_json()
        case _:
            raise missing('unknown bench route')


def serve_bench_station(db_path, port=0):
    initialize_bench_station(db_path)
    return json_server(db_path, dispatch_bench_request, port)


def main():
    parser, _ = service_parser('Offline press bench')
    args = parser.parse_args()
    if args.command == 'init':
        initialize_bench_station(args.db)
    else:
        run_server(serve_bench_station(args.db, args.port))


if __name__ == '__main__':
    main()
