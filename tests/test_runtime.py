import json
import unittest
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from bench.station import initialize_bench_station, serve_bench_station
from delivery.counter import initialize_delivery_counter, serve_delivery_counter
from orders.counter import import_sample, initialize_order_counter, serve_order_counter
from workshop import Problem, database


SAMPLES = Path(__file__).resolve().parent.parent / 'samples'


def sample(name):
    return json.loads((SAMPLES / name).read_text(encoding='utf-8'))


@contextmanager
def running(factory, path):
    with factory(path) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        try:
            yield server.server_address
        finally:
            server.shutdown()
            thread.join(timeout=5)
            if thread.is_alive():
                raise RuntimeError('HTTP server thread did not stop')


def request(address, method, path, payload=None, *, discard=False):
    conn = HTTPConnection(*address, timeout=5)
    try:
        body = json.dumps(payload).encode('utf-8') if payload is not None else None
        conn.request(method, path, body=body, headers={'Content-Type': 'application/json'})
        with conn.getresponse() as response:
            if discard:
                # Receiving headers establishes that the endpoint has committed its operation.
                return response.status, None
            return response.status, json.loads(response.read())
    finally:
        conn.close()


def ok(address, method, path, payload=None):
    status, body = request(address, method, path, payload)
    if status != 200:
        raise AssertionError(f'{method} {path} returned {status}: {body}')
    return body


def face(x, color):
    return {'cell': [x, 0], 'color': color}


def issue(address, paper_id, edition_id='E1'):
    return ok(address, 'POST', '/orders', {
        'order_id': f'O-{paper_id}', 'paper_id': paper_id, 'edition_id': edition_id,
    })


def pickup_body(packet, actual_paper=None):
    return {'packet': packet, 'paper_id': actual_paper or packet['paper_id']}


def press_body(paper_id, layers=(('red', None), ('white', 'blue')), operation_id=None):
    return {
        'order_id': f'O-{paper_id}',
        'operation_id': operation_id or f'J-{paper_id}',
        'cells': [{'cell': [x, 0], 'layers': list(colors)} for x, colors in enumerate(layers)],
    }


def inspection_body(paper_id, receipt, *, observations=None, inspection_id=None):
    return {
        'paper_id': paper_id,
        'inspection_id': inspection_id or f'I-{paper_id}',
        'receipt': receipt,
        'observations': [face(0, 'red'), face(1, 'blue')] if observations is None else observations,
    }


def release_body(paper_id, inspection_id=None):
    return {'paper_id': paper_id, 'inspection_id': inspection_id or f'I-{paper_id}'}


def run_day(directory):
    counter_db, bench_db = directory / 'counter.sqlite', directory / 'bench.sqlite'
    register = sample('register.json')
    import_sample(counter_db, register)
    drafts = sample('editions.json')
    press = press_body('P')
    inspection = inspection_body('P', None)
    with running(serve_bench_station, bench_db) as bench:
        with running(serve_order_counter, counter_db) as orders:
            original = ok(orders, 'POST', '/editions', drafts[0])
            revised = ok(orders, 'POST', '/editions', drafts[1])
            packet = issue(orders, 'P')
            issue(orders, 'Q')
            wrong_pickup, _ = request(bench, 'POST', '/bench/pickups', pickup_body(packet, 'Q'))
            ack = ok(bench, 'POST', '/bench/pickups', pickup_body(packet))
            settled = ok(orders, 'POST', '/orders/O-P/pickup-ack', ack)
            ack_status = ok(orders, 'GET', '/orders/O-P')['status']
        loss_status, _ = request(bench, 'POST', '/bench/impressions', press, discard=True)
        actual_receipt = ok(bench, 'POST', '/bench/impressions', press)
        from_lookup = ok(bench, 'GET', '/bench/impressions/J-P')
        with database(bench_db) as db:
            impression_count = db.execute('SELECT count(*) FROM press_facts').fetchone()[0]
    inspection['receipt'] = actual_receipt
    with running(serve_delivery_counter, counter_db) as delivery:
        accepted = ok(delivery, 'POST', '/inspections', inspection)
        first_delivery = ok(delivery, 'POST', '/deliveries', release_body('P'))
    with running(serve_delivery_counter, counter_db) as delivery:
        lookup = ok(delivery, 'GET', '/deliveries/P')
        report = ok(delivery, 'GET', '/classes/C/deliveries')
        replay_delivery = ok(delivery, 'POST', '/deliveries', release_body('P'))

    red_blue = [face(0, 'red'), face(1, 'blue')]
    expected = {'E1': red_blue, 'E2': [face(0, 'white'), face(1, 'red')]}
    actual = {'E1': original['surface'], 'E2': revised['surface']}
    downstream_expected = {
        'target': red_blue, 'actual_press': red_blue, 'wrong_pickup': 409,
        'ack_for_paper': 'P', 'ack_same': True, 'ack_status': 'picked_up',
        'response_headers': 200, 'press_count': 1, 'press_replay_same': True,
        'inspection_status': 'passed', 'delivery_count': 1, 'report_papers': ['P'],
        'edition_id': 'E1', 'revision_id': 'R1', 'lookup_surface': red_blue,
        'release_replay_same': True,
    }
    downstream_actual = {
        'target': packet['target'], 'actual_press': actual_receipt['surface'], 'wrong_pickup': wrong_pickup,
        'ack_for_paper': ack['paper_id'], 'ack_same': settled == ack, 'ack_status': ack_status,
        'response_headers': loss_status, 'press_count': impression_count,
        'press_replay_same': from_lookup == actual_receipt,
        'inspection_status': accepted['status'], 'delivery_count': report['count'],
        'report_papers': [entry['receipt']['paper_id'] for entry in report['deliveries']],
        'edition_id': lookup['receipt']['edition_id'], 'revision_id': lookup['edition']['revision_id'],
        'lookup_surface': lookup['edition']['surface'],
        'release_replay_same': first_delivery == replay_delivery == lookup['receipt'],
    }
    if expected != actual or downstream_expected != downstream_actual or report['deliveries'] != [lookup]:
        raise AssertionError({'expected': expected, 'actual': actual,
                              'expected_flow': downstream_expected, 'actual_flow': downstream_actual})
    marker = {
        'case_id': 'v8',
        'input': {'drafts': drafts, 'press': press, 'observations': inspection['observations']},
        'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': ['proof/composite.py', 'proof/editions.py', 'orders/issue.py', 'bench/intake.py',
                       'bench/pressing.py', 'inspection/results.py', 'delivery/release.py',
                       'delivery/class_report.py'],
        'oracle': '手算两格。红底的透明层保留红色，白底的蓝层显示蓝色。R2 逐格为白、红。C 班只实际接收 P 一张，复领仍引用 R1。',
    }
    print('POINTWISE_SCENARIO ' + json.dumps(marker, ensure_ascii=False, separators=(',', ':')), flush=True)


def run_repair_day(directory):
    """Demonstrate a one-cell repair end to end across the three stations."""
    from tests.test_repair import running as repair_running, ok as repair_ok

    counter_db, bench_db = directory / 'repair-counter.sqlite', directory / 'repair-bench.sqlite'
    samples = sample('repair_papers.json')
    import_sample(counter_db, {'classes': [{'class_id': 'CR', 'title': '返修班'}],
                               'papers': [{'paper_id': 'P', 'class_id': 'CR'},
                                          {'paper_id': 'Q', 'class_id': 'CR'}]})
    fixtures = {'papers': {name: samples['papers'][name] for name in ('P', 'Q')}}
    with repair_running(serve_bench_station, bench_db, repair_fixtures=fixtures) as bench:
        with repair_running(serve_order_counter, counter_db) as orders:
            repair_ok(orders, 'POST', '/editions', samples['edition'])
            packets = {}
            for paper in ('P', 'Q'):
                packets[paper] = repair_ok(orders, 'POST', '/orders', {
                    'order_id': f'O-{paper}', 'paper_id': paper, 'edition_id': 'E-R',
                })
                repair_ok(bench, 'POST', '/bench/pickups', {'packet': packets[paper], 'paper_id': paper})
            permits = {}
            for paper in ('P', 'Q'):
                permits[paper] = repair_ok(orders, 'POST', '/repair-orders', {
                    'repair_id': f'R-{paper}', 'paper_id': paper, 'edition_id': 'E-R',
                    'cell': [0, 0], 'allow_cover_edge': True,
                    'states': [samples['papers']['P'], samples['papers']['Q']],
                })['permit']
            blue_press = {}
            for paper in ('P', 'Q'):
                blue_press[paper] = repair_ok(bench, 'POST', '/bench/impressions', {
                    'order_id': f'O-{paper}', 'operation_id': f'J-{paper}',
                    'cells': [{'cell': [0, 0], 'layers': ['blue']},
                              {'cell': [1, 0], 'layers': ['red']}],
                })
        # The order counter is closed; all further repair work is offline.
        def act(permit, paper, operation, action):
            return repair_ok(bench, 'POST', f"/bench/repairs/{permit['repair_id']}/actions", {
                'permit': permit, 'paper_id': paper, 'operation_id': operation, 'action': action,
            })
        p_probe = act(permits['P'], 'P', 'P1', 'probe')
        p_peel = act(permits['P'], 'P', 'P2', 'peel')
        q_probe = act(permits['Q'], 'Q', 'Q1', 'probe')
        q_cover = act(permits['Q'], 'Q', 'Q2', 'cover')
    with repair_running(serve_delivery_counter, counter_db) as delivery:
        for paper, receipt in (('P', p_peel['receipt']), ('Q', q_cover['receipt'])):
            repair_ok(delivery, 'POST', '/inspections', {
                'paper_id': paper, 'inspection_id': f'I-{paper}', 'receipt': blue_press[paper],
                'observations': [face(0, 'blue'), face(1, 'red')],
            })
            repair_ok(delivery, 'POST', f'/deliveries/{paper}/repair-receipt', receipt)
            status, _ = request(delivery, 'POST', '/deliveries', release_body(paper, f'I-{paper}'))
            if status != 200:
                raise AssertionError(f'repair delivery for {paper} returned {status}')
        p_lookup = repair_ok(delivery, 'GET', '/deliveries/P')
        q_lookup = repair_ok(delivery, 'GET', '/deliveries/Q')
        report = repair_ok(delivery, 'GET', '/classes/CR/deliveries')
    expected = {
        'P_probe': ('white', [0, 0]),
        'P_peel': {'color': 'white', 'cover_edge': False},
        'Q_probe': ('black', [0, 0]),
        'Q_cover': {'color': 'white', 'cover_edge': True},
        'P_target': 'white', 'Q_target': 'white',
        'delivered': ['P', 'Q'],
        'P_repair_receipt': p_peel['receipt'],
        'Q_repair_receipt': q_cover['receipt'],
    }
    actual = {
        'P_probe': (p_probe['step']['corner_mark'], [0, 0]),
        'P_peel': p_peel['step']['face'],
        'Q_probe': (q_probe['step']['corner_mark'], [0, 0]),
        'Q_cover': q_cover['step']['face'],
        'P_target': p_peel['step']['face']['color'],
        'Q_target': q_cover['step']['face']['color'],
        'delivered': [entry['receipt']['paper_id'] for entry in report['deliveries']],
        'P_repair_receipt': p_lookup['repair_receipt'],
        'Q_repair_receipt': q_lookup['repair_receipt'],
    }
    if expected != actual:
        raise AssertionError({'expected': expected, 'actual': actual})
    marker = {
        'case_id': 'repair',
        'input': {'edition': samples['edition'], 'states': fixtures['papers']},
        'expected': {k: v for k, v in expected.items() if not k.endswith('_receipt')},
        'actual': {k: v for k, v in actual.items() if not k.endswith('_receipt')},
        'code_paths': ['repair/model.py', 'repair/permits.py', 'repair/bench.py',
                       'repair/delivery_gate.py', 'bench/station.py', 'delivery/release.py'],
        'oracle': ('同一张蓝面、白底与黑角。P 试揭读白角后揭层露白；Q 读黑角后覆贴白。'
                   '两者各自核收完工原执，凭本纸检查签交，第二格原检查照常查回。'),
    }
    print('POINTWISE_SCENARIO ' + json.dumps(marker, ensure_ascii=False, separators=(',', ':')),
          flush=True)


class WorkflowCase(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.directory = Path(workspace.name)
        self.counter_db = self.directory / 'counter.sqlite'
        self.bench_db = self.directory / 'bench.sqlite'
        import_sample(self.counter_db, sample('register.json'))

    def orders(self):
        return running(serve_order_counter, self.counter_db)

    def bench(self):
        return running(serve_bench_station, self.bench_db)

    def delivery(self):
        return running(serve_delivery_counter, self.counter_db)

    def freeze(self, orders, index=0):
        return ok(orders, 'POST', '/editions', sample('editions.json')[index])

    def make_press(self, orders, bench, paper_id):
        packet = issue(orders, paper_id)
        ok(bench, 'POST', '/bench/pickups', pickup_body(packet))
        return ok(bench, 'POST', '/bench/impressions', press_body(paper_id))


class RuntimeTests(WorkflowCase):
    def test_v8_end_to_end_day(self):
        run_day(self.directory)

    def test_repair_day_end_to_end(self):
        run_repair_day(self.directory)

    def test_v8_reopen_init_and_sample_conflict(self):
        seed = sample('register.json')
        self.assertEqual(import_sample(self.counter_db, seed), seed)
        with self.orders() as orders, self.bench() as bench, self.delivery() as delivery:
            edition = self.freeze(orders)
            receipt = self.make_press(orders, bench, 'P')
            ok(delivery, 'POST', '/inspections', inspection_body('P', receipt))
            original = ok(delivery, 'POST', '/deliveries', release_body('P'))
        with database(self.counter_db) as db:
            db.execute('UPDATE classes SET title = ? WHERE class_id = ?', ('老师改班名', 'C'))
        for _ in range(2):
            initialize_order_counter(self.counter_db)
            initialize_delivery_counter(self.counter_db)
            initialize_bench_station(self.bench_db)
        sample_conflict = {**seed, 'classes': [{'class_id': 'C-new', 'title': '新增班'}, *seed['classes']]}
        with self.assertRaises(Problem) as outcome:
            import_sample(self.counter_db, sample_conflict)
        self.assertEqual(outcome.exception.status, 409)
        with self.delivery() as delivery, self.bench() as bench:
            lookup = ok(delivery, 'GET', '/deliveries/P')
            self.assertEqual(lookup, {'receipt': original, 'edition': edition})
            self.assertEqual(ok(bench, 'GET', '/bench/impressions/J-P'), receipt)
            report = ok(delivery, 'GET', '/classes/C/deliveries')
            self.assertEqual(report['class']['title'], '老师改班名')
            self.assertEqual(report['count'], 1)
            self.assertEqual(request(delivery, 'GET', '/classes/C-new/deliveries')[0], 404)
        with database(self.counter_db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM papers').fetchone()[0], 3)
            self.assertEqual(db.execute('SELECT count(*) FROM classes').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT count(*) FROM deliveries').fetchone()[0], 1)
        with database(self.bench_db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM press_facts').fetchone()[0], 1)


if __name__ == '__main__':
    with TemporaryDirectory() as directory:
        run_day(Path(directory))
        run_repair_day(Path(directory))
