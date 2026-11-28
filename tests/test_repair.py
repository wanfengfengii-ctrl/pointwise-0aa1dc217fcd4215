from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

import unittest

from bench.station import serve_bench_station
from delivery.counter import serve_delivery_counter
from orders.counter import import_sample, serve_order_counter
from tests.test_runtime import face, request, sample


def ok(address, method, path, payload=None):
    status, body = request(address, method, path, payload)
    if status != 200:
        raise AssertionError(f'{method} {path} returned {status}: {body}')
    return body


@contextmanager
def running(factory, *args, **kwargs):
    with factory(*args, **kwargs) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        try:
            yield server.server_address
        finally:
            server.shutdown()
            thread.join(timeout=5)
            if thread.is_alive():
                raise RuntimeError('HTTP server thread did not stop')


def repair_samples():
    return sample('repair_papers.json')


def repair_case(name):
    for case in repair_samples()['cases']:
        if case['name'] == name:
            return case
    raise KeyError(name)


class RepairCase(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.directory = Path(workspace.name)
        self.counter_db = self.directory / 'counter.sqlite'
        self.bench_db = self.directory / 'bench.sqlite'
        import_sample(self.counter_db, sample('register.json'))
        self.samples = repair_samples()
        self.states = self.samples['papers']

    def bench(self, paper_ids=None):
        fixtures = {
            'papers': {paper: self.states[paper] for paper in (paper_ids or self.states)}
        }
        return running(serve_bench_station, self.bench_db, repair_fixtures=fixtures)

    def empty_bench(self):
        other = self.directory / 'untaken-bench.sqlite'
        return running(serve_bench_station, other,
                       repair_fixtures={'papers': dict(self.states)})

    def orders(self):
        return running(serve_order_counter, self.counter_db)

    def delivery(self):
        return running(serve_delivery_counter, self.counter_db)

    def freeze(self, orders):
        return ok(orders, 'POST', '/editions', self.samples['edition'])

    def enroll(self, orders, paper_id, class_id='C'):
        try:
            ok(orders, 'POST', '/classes', {'class_id': class_id, 'title': class_id + ' 班'})
        except AssertionError:
            pass
        ok(orders, 'POST', '/papers', {'paper_id': paper_id, 'class_id': class_id})

    def prepare(self, orders, bench, paper_ids):
        for paper_id in paper_ids:
            self.enroll(orders, paper_id)
            packet = ok(orders, 'POST', '/orders', {
                'order_id': f'O-{paper_id}', 'paper_id': paper_id, 'edition_id': 'E-R',
            })
            ok(bench, 'POST', '/bench/pickups', {'packet': packet, 'paper_id': paper_id})

    def repair_body(self, repair_id, paper_id, state_names, *, allow_edge=True, cell=(0, 0),
                    edition_id='E-R'):
        return {
            'repair_id': repair_id,
            'paper_id': paper_id,
            'edition_id': edition_id,
            'cell': list(cell),
            'allow_cover_edge': allow_edge,
            'states': [self.states[name] for name in state_names],
        }

    def issue(self, orders, repair_id, paper_id, state_names, **kwargs):
        return ok(orders, 'POST', '/repair-orders',
                  self.repair_body(repair_id, paper_id, state_names, **kwargs))

    def action(self, bench, permit, paper_id, operation_id, action):
        return ok(bench, 'POST', f"/bench/repairs/{permit['repair_id']}/actions", {
            'permit': permit, 'paper_id': paper_id,
            'operation_id': operation_id, 'action': action,
        })

    def rejected_action(self, bench, permit, paper_id, operation_id, action):
        return request(bench, 'POST', f"/bench/repairs/{permit['repair_id']}/actions", {
            'permit': permit, 'paper_id': paper_id,
            'operation_id': operation_id, 'action': action,
        })[0]

    def press(self, bench, paper_id, layers, operation_id=None):
        return ok(bench, 'POST', '/bench/impressions', {
            'order_id': f'O-{paper_id}',
            'operation_id': operation_id or f'J-{paper_id}',
            'cells': [{'cell': [x, 0], 'layers': list(colors)} for x, colors in enumerate(layers)],
        })

    def inspect(self, delivery, paper_id, receipt, observations, inspection_id=None):
        return ok(delivery, 'POST', '/inspections', {
            'paper_id': paper_id,
            'inspection_id': inspection_id or f'I-{paper_id}',
            'receipt': receipt,
            'observations': observations,
        })

    def release(self, delivery, paper_id, inspection_id):
        return request(delivery, 'POST', '/deliveries', {
            'paper_id': paper_id, 'inspection_id': inspection_id,
        })


class RepairIssuanceTests(RepairCase):
    def test_issue_freezes_target_and_returns_first_actions(self):
        with self.orders() as orders:
            self.freeze(orders)
            self.enroll(orders, 'P')
            ok(orders, 'POST', '/orders', {'order_id': 'O-P', 'paper_id': 'P', 'edition_id': 'E-R'})
            issued = self.issue(orders, 'RP', 'P', ['P', 'Q'])
            self.assertEqual(issued['status'], 'pending')
            self.assertIsNone(issued['receipt'])
            self.assertEqual(issued['permit']['target_color'], 'white')
            self.assertEqual(issued['permit']['cell'], [0, 0])
            self.assertEqual(issued['first_actions'], ['probe'])
            self.assertEqual(ok(orders, 'GET', '/repair-orders/RP'), issued)
            self.assertEqual(self.issue(orders, 'RP', 'P', ['P', 'Q']), issued)
            self.assertEqual(self.issue(orders, 'RP', 'P', ['Q', 'P']), issued)

    def test_reissue_changed_parameters_conflict(self):
        with self.orders() as orders:
            self.freeze(orders)
            self.enroll(orders, 'P')
            ok(orders, 'POST', '/orders', {'order_id': 'O-P', 'paper_id': 'P', 'edition_id': 'E-R'})
            issued = self.issue(orders, 'RP', 'P', ['P', 'Q'])
            changed_edges = self.repair_body('RP', 'P', ['P', 'Q'], allow_edge=False)
            self.assertEqual(request(orders, 'POST', '/repair-orders', changed_edges)[0], 409)
            other_paper = self.repair_body('RP', 'Q', ['P', 'Q'])
            self.assertEqual(request(orders, 'POST', '/repair-orders', other_paper)[0], 409)
            self.assertEqual(ok(orders, 'GET', '/repair-orders/RP'), issued)

    def test_same_corner_never_issues(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['S'])
            body = self.repair_body('RS', 'S', ['P', 'S'])
            self.assertEqual(request(orders, 'POST', '/repair-orders', body)[0], 409)
            self.assertEqual(request(orders, 'GET', '/repair-orders/RS')[0], 404)

    def test_bare_only_without_cover_edge_never_issues(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['P'])
            body = self.repair_body('RP', 'P', ['P', 'Q'], allow_edge=False)
            self.assertEqual(request(orders, 'POST', '/repair-orders', body)[0], 409)

    def test_paper_without_order_cannot_issue(self):
        with self.orders() as orders:
            self.freeze(orders)
            self.enroll(orders, 'P')
            body = self.repair_body('RP', 'P', ['P', 'Q'])
            self.assertEqual(request(orders, 'POST', '/repair-orders', body)[0], 409)

    def test_shared_initial_face_must_differ_from_target(self):
        with self.orders() as orders:
            self.freeze(orders)
            self.enroll(orders, 'P')
            ok(orders, 'POST', '/orders', {'order_id': 'O-P', 'paper_id': 'P', 'edition_id': 'E-R'})
            body = self.repair_body('RP', 'P', ['P', 'Q'])
            body['states'][0] = {**body['states'][0], 'top_color': 'white'}
            body['states'][1] = {**body['states'][1], 'top_color': 'white'}
            self.assertEqual(request(orders, 'POST', '/repair-orders', body)[0], 422)


class RepairBenchTests(RepairCase):
    def test_split_corner_offline_peel_and_cover(self):
        with self.bench() as bench, self.orders() as orders:
            self.freeze(orders)
            self.prepare(orders, bench, ['P', 'Q'])
            p_permit = self.issue(orders, 'RP', 'P', ['P', 'Q'])['permit']
            q_permit = self.issue(orders, 'RQ', 'Q', ['P', 'Q'])['permit']
        # The order counter is down; the bench works from the carried permit alone.
        with self.assertRaises(OSError):
            request(orders, 'GET', '/repair-orders/RP')
        with self.bench() as bench:
            p_probe = self.action(bench, p_permit, 'P', 'A1', 'probe')
            self.assertEqual(p_probe['step']['corner_mark'], 'white')
            self.assertEqual(p_probe['step']['face'], {'color': 'blue', 'cover_edge': False})
            self.assertFalse(p_probe['complete'])
            self.assertIsNone(p_probe['receipt'])
            self.assertEqual(p_probe['next_actions'], ['peel'])
            p_peel = self.action(bench, p_permit, 'P', 'A2', 'peel')
            self.assertTrue(p_peel['complete'])
            self.assertEqual(p_peel['next_actions'], [])
            self.assertIsNone(p_peel['step']['corner_mark'])
            self.assertEqual(p_peel['step']['face'], {'color': 'white', 'cover_edge': False})

            q_probe = self.action(bench, q_permit, 'Q', 'B1', 'probe')
            self.assertEqual(q_probe['step']['corner_mark'], 'black')
            self.assertEqual(q_probe['next_actions'], ['cover'])
            q_cover = self.action(bench, q_permit, 'Q', 'B2', 'cover')
            self.assertTrue(q_cover['complete'])
            self.assertEqual(q_cover['step']['face'], {'color': 'white', 'cover_edge': True})
            self.assertEqual([step['action'] for step in q_cover['receipt']['steps']],
                             ['probe', 'cover'])
        with self.bench() as bench:
            self.assertEqual(self.action(bench, p_permit, 'P', 'A1', 'probe'), p_probe)
            self.assertEqual(self.action(bench, p_permit, 'P', 'A2', 'peel'), p_peel)
            self.assertEqual(self.rejected_action(bench, p_permit, 'P', 'A2', 'cover'), 409)
            self.assertEqual(self.rejected_action(bench, p_permit, 'Q', 'A9', 'peel'), 409)
            self.assertEqual(self.rejected_action(bench, p_permit, 'P', 'A9', 'cover'), 409)
            self.assertEqual(self.rejected_action(bench, q_permit, 'Q', 'B3', 'probe'), 409)
            p_lookup = ok(bench, 'GET', '/bench/repairs/RP')
            self.assertEqual(p_lookup['status'], 'repaired')
            self.assertEqual(p_lookup['receipt'], p_peel['receipt'])

    def test_wrong_paper_or_untaken_order(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['P', 'Q'])
            permit = self.issue(orders, 'RP', 'P', ['P', 'Q'])['permit']
            self.assertEqual(self.rejected_action(bench, permit, 'Q', 'A1', 'probe'), 409)
        with self.empty_bench() as bench:
            # This fresh bench database has no pickup for P.
            self.assertEqual(self.rejected_action(bench, permit, 'P', 'A1', 'probe'), 409)

    def test_both_cover_route_has_no_corner_mark(self):
        with self.bench() as bench, self.orders() as orders:
            self.freeze(orders)
            self.prepare(orders, bench, ['D'])
            permit = self.issue(orders, 'RD', 'D', ['D', 'Q'])['permit']
        with self.bench() as bench:
            covered = self.action(bench, permit, 'D', 'B1', 'cover')
            self.assertTrue(covered['complete'])
            self.assertIsNone(covered['step']['corner_mark'])
            self.assertEqual(covered['step']['face'], {'color': 'white', 'cover_edge': True})
            self.assertEqual([s['action'] for s in covered['receipt']['steps']], ['cover'])

    def test_face_after_peel_keeps_actual_history(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['U', 'V'])
            u_permit = self.issue(orders, 'RU', 'U', ['U', 'V'])['permit']
            v_permit = self.issue(orders, 'RV', 'V', ['U', 'V'])['permit']
        with self.bench() as bench:
            self.assertEqual(self.action(bench, u_permit, 'U', 'A1', 'probe')['step']['corner_mark'],
                             'white')
            u_peel = self.action(bench, u_permit, 'U', 'A2', 'peel')
            self.assertTrue(u_peel['complete'])
            self.assertEqual(u_peel['step']['face'], {'color': 'white', 'cover_edge': False})

            self.assertEqual(self.action(bench, v_permit, 'V', 'B1', 'probe')['step']['corner_mark'],
                             'white')
            v_peel = self.action(bench, v_permit, 'V', 'B2', 'peel')
            self.assertFalse(v_peel['complete'])
            self.assertEqual(v_peel['step']['face'], {'color': 'red', 'cover_edge': False})
            self.assertEqual(v_peel['next_actions'], ['cover'])
            v_cover = self.action(bench, v_permit, 'V', 'B3', 'cover')
            self.assertTrue(v_cover['complete'])
            self.assertEqual(v_cover['step']['face'], {'color': 'white', 'cover_edge': True})
            self.assertEqual([s['action'] for s in v_cover['receipt']['steps']],
                             ['probe', 'peel', 'cover'])


class RepairDeliveryTests(RepairCase):
    def _prepared(self, paper_ids):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, paper_ids)
            permits = {
                paper: self.issue(orders, f'R{paper}', paper, ['P', 'Q'])['permit']
                for paper in paper_ids
            }
        return permits

    def test_old_passed_inspection_cannot_deliver_waiting_paper(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['P'])
            permit = self.issue(orders, 'RP', 'P', ['P', 'Q'])['permit']
            white = self.press(bench, 'P', (('white',), ('red',)))
        with self.delivery() as delivery:
            result = self.inspect(delivery, 'P', white, [face(0, 'white'), face(1, 'red')],
                                  inspection_id='I-PASS')
            self.assertEqual(result['status'], 'passed')
            self.assertEqual(self.release(delivery, 'P', 'I-PASS')[0], 409)
            self.assertEqual(request(delivery, 'GET', '/deliveries/P')[0], 404)
            self.assertEqual(ok(delivery, 'GET', '/repair-orders/RP')['status'], 'pending')

    def test_repair_receipt_closes_only_its_cell(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['P'])
            permit = self.issue(orders, 'RP', 'P', ['P', 'Q'])['permit']
            blue_press = self.press(bench, 'P', (('blue',), ('red',)))
        with self.bench() as bench:
            self.action(bench, permit, 'P', 'P1', 'probe')
            receipt = self.action(bench, permit, 'P', 'P2', 'peel')['receipt']
        self.assertEqual([s['action'] for s in receipt['steps']], ['probe', 'peel'])
        with self.delivery() as delivery:
            self.inspect(delivery, 'P', blue_press, [face(0, 'blue'), face(1, 'red')],
                         inspection_id='I-BLUE')
            self.assertEqual(request(delivery, 'POST', '/deliveries/P/repair-receipt', receipt)[0], 200)
            self.assertEqual(ok(delivery, 'POST', '/deliveries/P/repair-receipt', receipt), receipt)
            self.assertEqual(self.release(delivery, 'P', 'I-BLUE')[0], 200)
            lookup = ok(delivery, 'GET', '/deliveries/P')
            self.assertEqual(lookup['repair_receipt'], receipt)
            self.assertEqual(lookup['edition']['edition_id'], 'E-R')

    def test_other_paper_receipt_and_tampering_rejected(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['P', 'Q'])
            p_permit = self.issue(orders, 'RP', 'P', ['P', 'Q'])['permit']
            q_permit = self.issue(orders, 'RQ', 'Q', ['P', 'Q'])['permit']
            blue_press = self.press(bench, 'P', (('blue',), ('red',)))
            q_blue = self.press(bench, 'Q', (('blue',), ('red',)))
        with self.bench() as bench:
            self.action(bench, p_permit, 'P', 'P1', 'probe')
            p_receipt = self.action(bench, p_permit, 'P', 'P2', 'peel')['receipt']
            self.action(bench, q_permit, 'Q', 'Q1', 'probe')
            q_receipt = self.action(bench, q_permit, 'Q', 'Q2', 'cover')['receipt']
        with self.delivery() as delivery:
            self.inspect(delivery, 'P', blue_press, [face(0, 'blue'), face(1, 'red')],
                         inspection_id='I-P')
            self.inspect(delivery, 'Q', q_blue, [face(0, 'blue'), face(1, 'red')],
                         inspection_id='I-Q')
            # Q's receipt can never close P's repair.
            self.assertEqual(request(delivery, 'POST', '/deliveries/P/repair-receipt', q_receipt)[0], 409)
            self.assertEqual(request(delivery, 'GET', '/deliveries/P')[0], 404)
            for bad in ({**p_receipt, 'paper_id': 'Q'},
                        {**p_receipt, 'order_id': 'O-Q'},
                        {**p_receipt, 'steps': p_receipt['steps'][:1]},
                        {**p_receipt, 'steps': [{**p_receipt['steps'][0], 'action': 'cover'}]}):
                self.assertEqual(request(delivery, 'POST', '/deliveries/P/repair-receipt', bad)[0], 409)
            self.assertEqual(request(delivery, 'GET', '/deliveries/P')[0], 404)
            self.assertEqual(ok(delivery, 'POST', '/deliveries/P/repair-receipt', p_receipt), p_receipt)
            self.assertEqual(request(delivery, 'POST', '/deliveries/P/repair-receipt', p_receipt)[0], 200)

    def test_missing_other_cell_still_blocks(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['P'])
            permit = self.issue(orders, 'RP', 'P', ['P', 'Q'])['permit']
            partial = ok(bench, 'POST', '/bench/impressions', {
                'order_id': 'O-P', 'operation_id': 'J-PART',
                'cells': [{'cell': [0, 0], 'layers': ['blue']}],
            })
        with self.bench() as bench:
            self.action(bench, permit, 'P', 'P1', 'probe')
            receipt = self.action(bench, permit, 'P', 'P2', 'peel')['receipt']
        with self.delivery() as delivery:
            self.inspect(delivery, 'P', partial, [face(0, 'blue')], inspection_id='I-PART')
            self.assertEqual(request(delivery, 'POST', '/deliveries/P/repair-receipt', receipt)[0], 200)
            self.assertEqual(self.release(delivery, 'P', 'I-PART')[0], 409)
            self.assertEqual(request(delivery, 'GET', '/deliveries/P')[0], 404)

    def test_class_report_and_lookup_carry_repair_receipt(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['P'])
            permit = self.issue(orders, 'RP', 'P', ['P', 'Q'])['permit']
            blue_press = self.press(bench, 'P', (('blue',), ('red',)))
        with self.bench() as bench:
            self.action(bench, permit, 'P', 'P1', 'probe')
            receipt = self.action(bench, permit, 'P', 'P2', 'peel')['receipt']
        with self.delivery() as delivery:
            self.inspect(delivery, 'P', blue_press, [face(0, 'blue'), face(1, 'red')])
            ok(delivery, 'POST', '/deliveries/P/repair-receipt', receipt)
            self.assertEqual(self.release(delivery, 'P', 'I-P')[0], 200)
            report = ok(delivery, 'GET', '/classes/C/deliveries')
            self.assertEqual(report['count'], 1)
            self.assertEqual(report['deliveries'][0]['repair_receipt'], receipt)


class RepairRuntimeTests(RepairCase):
    def test_reopen_replays_and_lookups(self):
        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['P'])
            permit = self.issue(orders, 'RP', 'P', ['P', 'Q'])['permit']
        with self.bench() as bench:
            probe = self.action(bench, permit, 'P', 'P1', 'probe')
        with self.bench() as bench:
            self.assertEqual(self.action(bench, permit, 'P', 'P1', 'probe'), probe)
            self.assertEqual(ok(bench, 'GET', '/bench/repairs/RP')['steps'], [probe['step']])
        with self.orders() as orders:
            self.assertEqual(ok(orders, 'GET', '/repair-orders/RP')['first_actions'], ['probe'])

    def test_combined_api_server_routes_all_stations(self):
        from workshop_api import serve_workshop

        fixtures = {'papers': dict(self.states)}
        with running(serve_workshop, self.counter_db, self.bench_db, 0,
                     repair_fixtures=fixtures) as api:
            self.assertEqual(ok(api, 'GET', '/health'), {'status': 'ready'})
            self.freeze(api)
            self.enroll(api, 'P')
            packet = ok(api, 'POST', '/orders', {
                'order_id': 'O-P', 'paper_id': 'P', 'edition_id': 'E-R',
            })
            ok(api, 'POST', '/bench/pickups', {'packet': packet, 'paper_id': 'P'})
            permit = self.issue(api, 'RP', 'P', ['P', 'Q'])['permit']
            self.action(api, permit, 'P', 'P1', 'probe')
            receipt = self.action(api, permit, 'P', 'P2', 'peel')['receipt']
            self.assertEqual(ok(api, 'GET', '/repair-orders/RP')['status'], 'pending')
            self.assertEqual(ok(api, 'GET', '/bench/repairs/RP')['receipt'], receipt)
            self.assertEqual(ok(api, 'POST', '/deliveries/P/repair-receipt', receipt), receipt)
            self.assertEqual(ok(api, 'GET', '/repair-orders/RP')['status'], 'repaired')


class RepairCliTests(RepairCase):
    def test_serve_with_repair_fixtures_file(self):
        import json
        import subprocess
        import sys
        from urllib.parse import urlsplit

        with self.orders() as orders, self.bench() as bench:
            self.freeze(orders)
            self.prepare(orders, bench, ['P'])
            permit = self.issue(orders, 'RP', 'P', ['P', 'Q'])['permit']
        fixtures_path = self.directory / 'fixtures.json'
        fixtures_path.write_text(json.dumps({'papers': dict(self.states)}), encoding='utf-8')
        process = subprocess.Popen(
            [sys.executable, '-B', '-m', 'bench.station', '--db', str(self.bench_db),
             'serve', '--port', '0', '--repair-fixtures', str(fixtures_path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            cwd=str(Path(__file__).resolve().parent.parent),
        )
        try:
            address_line = process.stdout.readline().strip()
            url = urlsplit(address_line)
            address = (url.hostname, url.port)
            self.assertEqual(request(address, 'GET', '/bench/repairs/NONE')[0], 404)
            probe = self.action_http(address, permit, 'P', 'P1', 'probe')
            self.assertEqual(probe['step']['corner_mark'], 'white')
        finally:
            process.terminate()
            process.wait(timeout=5)
            process.stdout.close()
            process.stderr.close()

    def action_http(self, address, permit, paper_id, operation_id, action):
        return ok(address, 'POST', f"/bench/repairs/{permit['repair_id']}/actions", {
            'permit': permit, 'paper_id': paper_id,
            'operation_id': operation_id, 'action': action,
        })


if __name__ == '__main__':
    unittest.main()
