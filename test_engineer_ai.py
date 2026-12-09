from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import engineer_ai
from engineer_ai import EngineerAI, Toolbox, numbers_in, ungrounded
from race_engineer import Engineer
from test_race_engineer import arc, as_run, line, packets


def build_review(directory, overview=False):
    route = line(-100, -22, 0, -22) + arc(0, 0, 22, -90, 90) + line(0, 22, -100, 22)
    a, b = packets(route, 26), packets(route, 23)
    one, two = as_run(a), as_run(b, 'b' * 32)
    with closing(sqlite3.connect(directory / 'drivebook.sqlite3')):
        pass
    engine = Engineer(directory)
    with patch.object(engine, 'packets', side_effect=lambda run: (a if run == one else b, [1, 3, 750])):
        review = engine.review(one, [two], two.key, 'car')
        if overview:
            review = dict(review, view='all', overview=engine.overview([one, two]))
        return review


class Fake:
    """Stands in for HTTP. Scripts the model's replies and records every request."""

    def __init__(self, replies, tags=('qwen3:8b',), capabilities=('completion', 'tools'), down=False):
        self.replies, self.tags, self.capabilities, self.down = list(replies), tags, capabilities, down
        self.requests = []

    def get(self, url, timeout, headers=None):
        if self.down:
            raise engineer_ai.ProviderError('connection refused')
        if url.endswith('/openai/models'):
            if headers != {'Authorization': 'Bearer g-key'}:
                raise engineer_ai.ProviderError('401: API key not valid')
            return dict(data=[dict(id='models/gemini-3.5-flash'), dict(id='models/gemini-3.5-flash-lite')])
        return dict(models=[dict(name=name) for name in self.tags])

    def post(self, url, payload, headers, timeout):
        if url.endswith('/api/show'):
            return dict(capabilities=list(self.capabilities))
        self.requests.append((url, json.loads(json.dumps(payload)), headers))
        if self.down:
            raise engineer_ai.ProviderError('connection refused')
        return self.replies.pop(0)


def ollama_tool(name, **arguments):
    return dict(message=dict(role='assistant', content='', tool_calls=[dict(function=dict(name=name, arguments=arguments))]))


def ollama_text(text):
    return dict(message=dict(role='assistant', content=text))


class GroundingTests(unittest.TestCase):
    def test_number_extraction(self):
        found = [(token, value) for token, value, _ in numbers_in('Lap 1:23.45, lost +0.42 s at Turn 3, S1 class, 3rd gear, 1,200 rpm')]
        self.assertEqual(found, [('1:23.45', 83.45), ('+0.42', .42), ('3', 3.), ('1,200', 1200.)])

    def test_rounding_is_allowed_but_invented_values_are_not(self):
        sources = [dict(delta_s=.4237, exit=81.66), 'race 83.452']
        self.assertEqual(ungrounded('You lost 0.42 s, exit 82 mph, finished 1:23.45', sources), [])
        self.assertEqual(ungrounded('You lost 0.47 s and braked 12 m late', sources), ['0.47', '12'])
        self.assertEqual(ungrounded('Turn 2 and two others', []), [])
        self.assertEqual(ungrounded('You lost 3 s there', []), ['3'])

    def test_gained_versus_lost_must_match_the_sign(self):
        sources = [dict(splits=[dict(split='T3', delta_s=.42), dict(split='T7', delta_s=-.31)])]
        self.assertEqual(ungrounded('You lost 0.42 s at T3. You gained 0.31 s at Turn 7.', sources), [])
        self.assertEqual(ungrounded('You gained 0.42 s at T3.', sources), ['0.42'])
        self.assertEqual(ungrounded('T7 was 0.31 s slower.', sources), ['0.31'])
        self.assertEqual(ungrounded('T3: +0.42 s. T7: -0.31 s.', sources), [])
        self.assertEqual(ungrounded('T3: -0.42 s.', sources), ['-0.42'])

    def test_a_gap_must_belong_to_the_turn_it_is_written_next_to(self):
        sources = [dict(splits=[dict(split='T3', delta_s=.42), dict(split='T7', delta_s=.31)])]
        self.assertEqual(ungrounded('You lost 0.31 s at T3.', sources), ['0.31'])
        self.assertEqual(ungrounded('You lost 0.31 s at T7 and 0.42 s at T3.', sources), [])


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.review = build_review(self.directory)
        self.ai = EngineerAI(self.directory)
        self.row = next(row for row in self.review['splits'] if row['corner'] == 1)

    def tearDown(self):
        self.temp.cleanup()

    def run_with(self, fake, question='Where did I lose time?', history=()):
        with patch.object(engineer_ai, '_post', fake.post), patch.object(engineer_ai, '_get', fake.get):
            return self.ai.ask(self.review, question, history)

    def test_tools_return_python_numbers(self):
        tools = Toolbox(self.review)
        overview = tools.call('race_overview', {})
        self.assertEqual(overview['gap_to_reference_s'], round(self.review['finish'], 3))
        losses = tools.call('time_by_split', dict(direction='loss'))['splits']
        self.assertEqual(losses[0]['delta_s'], round(max(r['delta'] for r in self.review['splits'] if r['delta'] is not None), 3))
        self.assertIn('error', tools.call('corner_detail', dict(turn=99)))
        self.assertIn('error', tools.call('delete_everything', {}))
        detail = tools.call('corner_detail', dict(turn=1))
        self.assertTrue(detail['attempt']['speed at the split end line'].endswith('mph'))

    def test_all_runs_view_lists_every_run_by_split(self):
        review = build_review(self.directory, overview=True)
        tools = Toolbox(review)
        self.assertEqual(tools.view, 'all')
        self.assertIn('run 1', tools.call('race_overview', {})['comparison'])
        result = tools.call('all_runs_by_split', dict(split='T1'))
        row = result['splits'][0]
        self.assertEqual(row['split'], 'T1')
        self.assertEqual(row['runs_measured'], 2)
        self.assertLessEqual(row['fastest_s'], row['slowest_s'])
        self.assertTrue(row['fastest_run'].startswith('run '))
        self.assertIn('error', tools.call('all_runs_by_split', dict(split='T99')))
        self.assertIn('error', Toolbox(self.review).call('all_runs_by_split', {}))
        side = tools.call('section_runs', dict(split='T1'))['runs']
        self.assertTrue(side and all(item['run'].startswith('run ') for item in side))
        self.assertTrue(side[0]['entry_speed'].endswith('mph'))
        picked = tools.call('section_runs', dict(split='T1', runs=[2, 1]))['runs']
        self.assertEqual([item['run'].split()[1] for item in picked], ['2', '1'])
        self.assertIn('error', tools.call('section_runs', dict(split='S99')))

    def test_grounded_answer_with_replay_links(self):
        delta = round(self.row['delta'], 2)
        fake = Fake([ollama_tool('time_by_split', direction='loss'), ollama_text(f'Turn 1 cost you {delta} s. Carry more speed.')])
        result = self.run_with(fake)
        self.assertTrue(result['grounded'])
        self.assertEqual(result['provider'], 'Ollama · qwen3:8b')
        self.assertEqual(result['evidence'][0]['label'], 'T1')
        self.assertEqual(result['evidence'][0]['time'], self.row['current']['start'])
        url, payload, _ = fake.requests[1]
        self.assertTrue(url.endswith('/api/chat'))
        self.assertEqual(payload['messages'][-1]['role'], 'tool')
        self.assertEqual(json.loads(payload['messages'][-1]['content'])['splits'][0]['split'], 'T1')

    def test_invented_number_is_corrected_or_never_shown(self):
        delta = round(self.row['delta'], 2)
        corrected = Fake([ollama_tool('race_overview'), ollama_text('You lost 2.87 s in Turn 1.'),
                          ollama_text(f'You lost {delta} s in Turn 1.')])
        result = self.run_with(corrected)
        self.assertIn(str(delta), result['text'])
        self.assertIn('not in any tool result: 2.87', corrected.requests[2][1]['messages'][-1]['content'])
        stubborn = Fake([ollama_tool('race_overview'), ollama_text('You lost 2.87 s.'), ollama_text('Really, 2.87 s.')])
        result = self.run_with(stubborn)
        self.assertNotIn('2.87', result['text'])
        self.assertTrue(result['provider'].startswith('Built-in answers'))

    def test_answer_without_tools_is_nudged(self):
        fake = Fake([ollama_text('Brake later everywhere.'), ollama_tool('race_overview'), ollama_text('Brake later into Turn 1.')])
        result = self.run_with(fake)
        self.assertEqual(result['text'], 'Brake later into Turn 1.')
        self.assertIn('Call the tools', fake.requests[1][1]['messages'][-1]['content'])

    def test_fallback_when_no_model(self):
        result = self.run_with(Fake([], down=True))
        self.assertIn('ollama.com', result['provider'])
        self.assertTrue(result['text'])
        result = self.run_with(Fake([], capabilities=('completion',)))
        self.assertIn('ollama pull', result['provider'])
        self.ai.save(dict(provider='off'))
        self.assertTrue(self.run_with(Fake([]))['provider'].startswith('Built-in answers'))

    def test_history_is_sent_and_limited(self):
        history = [dict(role='user', text='Where did I lose time?'), dict(role='assistant', text='Turn 1.'), dict(role='system', text='x')] * 5
        fake = Fake([ollama_tool('race_overview'), ollama_text('Same as before: Turn 1.')])
        self.run_with(fake, 'And now?', history)
        messages = fake.requests[0][1]['messages']
        self.assertEqual(messages[0]['role'], 'system')
        self.assertTrue(all(m['role'] in ('user', 'assistant') for m in messages[1:]))
        self.assertLessEqual(len(messages), 1 + engineer_ai.MAX_HISTORY + 1)
        with self.assertRaises(ValueError):
            self.ai.ask(self.review, 'x' * 501)

    def test_openai_compatible_and_anthropic_formats(self):
        self.ai.save(dict(provider='openai', model='some-model', base_url='https://example.test/v1', api_key='sk-test'))
        delta = round(self.row['delta'], 2)
        openai = Fake([dict(choices=[dict(message=dict(role='assistant', content=None, tool_calls=[dict(
            id='c1', type='function', function=dict(name='corner_detail', arguments='{"turn": 1}'))]))]),
                       dict(choices=[dict(message=dict(role='assistant', content=f'Turn 1: {delta} s.'))])])
        result = self.run_with(openai, 'What about turn 1?')
        self.assertTrue(result['grounded'])
        url, payload, headers = openai.requests[1]
        self.assertEqual(url, 'https://example.test/v1/chat/completions')
        self.assertEqual(headers['Authorization'], 'Bearer sk-test')
        self.assertEqual(payload['messages'][-1]['tool_call_id'], 'c1')
        self.ai.save(dict(provider='anthropic', api_key='ak-test'))
        anthropic = Fake([dict(content=[dict(type='tool_use', id='t1', name='race_overview', input={})]),
                          dict(content=[dict(type='text', text='Clean run.')])])
        result = self.run_with(anthropic)
        url, payload, headers = anthropic.requests[1]
        self.assertTrue(url.endswith('/v1/messages'))
        self.assertEqual(headers['x-api-key'], 'ak-test')
        self.assertEqual(payload['model'], 'claude-haiku-5-5')
        self.assertEqual(payload['messages'][-1]['content'][0]['tool_use_id'], 't1')
        self.assertEqual(result['text'], 'Clean run.')

    def test_gemini_free_key(self):
        self.ai.save(dict(provider='gemini'))
        with patch.object(engineer_ai, '_get', Fake([]).get):
            self.assertIn('aistudio.google.com', self.ai.status(True)['message'])
            self.ai.save(dict(provider='gemini', api_key='wrong'))
            self.assertIn('rejected', self.ai.status(True)['message'])
            status = self.ai.save(dict(provider='gemini', api_key='g-key'))
        self.assertTrue(status['active'])
        self.assertEqual(status['model'], 'gemini-3.5-flash-lite')
        self.assertIn('gemini-3.5-flash', status['installed'])
        delta = round(self.row['delta'], 2)
        signature = dict(google=dict(thought_signature='sig'))
        fake = Fake([dict(choices=[dict(message=dict(role='assistant', content=None, tool_calls=[dict(
            id='g1', type='function', extra_content=signature, function=dict(name='time_by_split', arguments='{}'))]))]),
                     dict(choices=[dict(message=dict(role='assistant', content=f'Turn 1 cost {delta} s.'))])])
        result = self.run_with(fake)
        self.assertEqual(result['provider'], 'Gemini · gemini-3.5-flash-lite')
        url, payload, headers = fake.requests[1]
        self.assertEqual(url, engineer_ai.GEMINI_URL + '/chat/completions')
        self.assertEqual(headers['Authorization'], 'Bearer g-key')
        self.assertEqual(payload['reasoning_effort'], 'low')
        self.assertEqual(payload['messages'][-2]['tool_calls'][0]['extra_content'], signature)
        limited = Fake([])
        limited.replies = []
        def quota(*args):
            raise engineer_ai.ProviderError('429: RESOURCE_EXHAUSTED')
        limited.post = quota
        result = self.run_with(limited)
        self.assertIn('midnight Pacific', result['provider'])
        self.assertTrue(result['text'])

    def test_settings_keep_keys_private(self):
        status = self.ai.save(dict(provider='anthropic', api_key='secret'))
        self.assertNotIn('secret', json.dumps(status))
        self.assertTrue(status['settings']['has_key'])
        self.ai.save(dict(provider='anthropic', model='claude-haiku-5-5'))
        self.assertEqual(self.ai.settings()['api_key'], 'secret')
        self.ai.save(dict(provider='openai', model='m', base_url='https://x.test/v1'))
        self.assertEqual(self.ai.settings()['api_key'], '')
        # Trying another provider and coming back keeps the saved key.
        self.ai.save(dict(provider='ollama', api_key=''))
        self.ai.save(dict(provider='anthropic', api_key=None))
        self.assertEqual(self.ai.settings()['api_key'], 'secret')
        self.assertNotIn('secret', json.dumps(self.ai.status()))
        with self.assertRaises(ValueError):
            self.ai.save(dict(provider='openai', base_url='http://remote.example/v1', api_key='k'))
        self.assertIn('engineer-ai.json', (Path(__file__).parent / '.gitignore').read_text())


if __name__ == '__main__':
    unittest.main()
