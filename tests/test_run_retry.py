"""run.py's network wait and the day's second chance (no network, no GitHub).

  python3 -m unittest discover -s tests
"""
import datetime
import io
import json
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts', 'places-copy'))
import run  # noqa: E402

SUNDAY = datetime.datetime(2026, 11, 29, 15, 45, tzinfo=datetime.timezone.utc)


def plan_out(retry, runs=None, error=None, asked=''):
    """The regions plan() writes for SUNDAY, with GitHub answering [runs] (or raising [error])."""
    with tempfile.NamedTemporaryFile('r+', suffix='.out') as out:
        args = types.SimpleNamespace(asked=asked, out=out.name, retry=retry)
        listed = mock.Mock(side_effect=error) if error else mock.Mock(return_value=runs or [])
        fake_now = mock.Mock(wraps=datetime.datetime)
        fake_now.now.return_value = SUNDAY
        env = {'GITHUB_REPOSITORY': 'o/r', 'GITHUB_RUN_ID': '99'}
        with mock.patch.object(run, 'list_runs', listed), mock.patch.object(run.datetime, 'datetime', fake_now), \
                mock.patch.dict(os.environ, env), redirect_stdout(io.StringIO()):
            run.plan(args)
        out.seek(0)
        return out.read().strip(), listed


def a_run(id_, conclusion, event='schedule', created='2026-11-29T09:42:51Z'):
    return {'id': id_, 'event': event, 'conclusion': conclusion, 'status': 'completed', 'created_at': created}


class SecondChance(unittest.TestCase):
    def test_first_schedule_runs_the_days_regions_without_asking_github(self):
        regions, listed = plan_out(retry=False)
        self.assertEqual(regions, 'regions=north-america')
        listed.assert_not_called()

    def test_second_chance_does_nothing_after_a_first_run_that_succeeded(self):
        regions, _ = plan_out(retry=True, runs=[a_run(1, 'success')])
        self.assertEqual(regions, 'regions=')

    def test_second_chance_runs_the_days_regions_again_after_a_failure(self):
        regions, _ = plan_out(retry=True, runs=[a_run(1, 'failure')])
        self.assertEqual(regions, 'regions=north-america')

    def test_the_first_run_is_the_earliest_scheduled_one_not_a_dispatch_nor_this_run(self):
        runs = [a_run(5, 'success', event='workflow_dispatch', created='2026-11-29T08:00:00Z'),
                a_run(1, 'failure', created='2026-11-29T09:42:51Z'),
                a_run(99, None, created='2026-11-29T15:40:10Z')]
        regions, _ = plan_out(retry=True, runs=runs)
        self.assertEqual(regions, 'regions=north-america')

    def test_runs_from_another_day_do_not_count(self):
        regions, _ = plan_out(retry=True, runs=[a_run(1, 'success', created='2026-11-28T09:42:00Z')])
        self.assertEqual(regions, 'regions=north-america')

    def test_runs_that_cannot_be_read_mean_running_again(self):
        regions, _ = plan_out(retry=True, error=RuntimeError('403'))
        self.assertEqual(regions, 'regions=north-america')

    def test_regions_asked_for_by_hand_are_cut_whatever_ran_before(self):
        regions, listed = plan_out(retry=True, runs=[a_run(1, 'success')], asked='europe-czech-republic')
        self.assertEqual(regions, 'regions=europe-czech-republic')
        listed.assert_not_called()


class NetworkWait(unittest.TestCase):
    def wait(self, answers):
        sleeps = []
        with mock.patch.object(run, 'reachable', mock.Mock(side_effect=answers)), \
                mock.patch.object(run.time, 'sleep', sleeps.append), redirect_stdout(io.StringIO()):
            ok = run.wait_for_geofabrik()
        return ok, sleeps

    def test_an_answer_at_once_waits_for_nothing(self):
        self.assertEqual(self.wait([True]), (True, []))

    def test_an_answer_after_a_while_is_waited_for(self):
        self.assertEqual(self.wait([False, False, True]), (True, [60, 120]))

    def test_no_answer_for_thirty_minutes_gives_up(self):
        ok, sleeps = self.wait([False] * 6)
        self.assertFalse(ok)
        self.assertEqual(sum(sleeps), 30 * 60)

    def test_cut_stops_before_anything_when_geofabrik_never_answers(self):
        args = types.SimpleNamespace(work=tempfile.mkdtemp(), regions=['north-america'])
        with mock.patch.object(run, 'wait_for_geofabrik', return_value=False), \
                mock.patch.object(run, 'fetch') as fetch, redirect_stdout(io.StringIO()), \
                self.assertRaises(SystemExit) as stop:
            run.cut(args)
        self.assertEqual(stop.exception.code, 1)
        fetch.assert_not_called()

    def test_an_http_error_is_an_answer(self):
        err = run.urllib.error.HTTPError('u', 404, 'Not Found', {}, None)
        with mock.patch.object(run.urllib.request, 'urlopen', side_effect=err):
            self.assertTrue(run.reachable('https://example.invalid/x'))

    def test_no_route_is_not_an_answer(self):
        err = run.urllib.error.URLError(OSError(101, 'Network is unreachable'))
        with mock.patch.object(run.urllib.request, 'urlopen', side_effect=err), redirect_stdout(io.StringIO()):
            self.assertFalse(run.reachable('https://example.invalid/x'))


if __name__ == '__main__':
    unittest.main()
