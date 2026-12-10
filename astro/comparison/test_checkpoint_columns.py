import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import torch

from epoch_comparison import Case, add_checkpoints, atomic_json, checkpoint_spec, publish


class CheckpointColumnsTest(unittest.TestCase):
    def test_pending_panel_keeps_tile_without_importing_unrelated_resources(self):
        with TemporaryDirectory() as tmp:
            product = Path(tmp)
            case = Case('tile', 'abell', 'F115W', 'sam', {}, None, 'science')
            base = {'roots': {'images': tmp, 'archive': tmp}, 'resources': {
                'science': {'root': 'images'}, 'unrelated': {'root': 'archive'}},
                'experiments': [{'id': 'tile', 'experiment_id': 'tile',
                    'sam_group_title': 'Abell', 'bands': ['F115W', 'F444W']}],
                'default_experiment': 'tile'}
            target = product / 'new'
            task = {'checkpoint': 'new', 'item': (case, 'original', None, None),
                    'target': target, 'provenance': {'params': {}}}
            path = publish(base, [task], {'new': ('sky', 'New · e24', product / 'e24.pt')},
                           product, comparisons_only=True, pending_targets={target})
            doc = json.loads(path.read_text())
            entry, = doc['experiments']
            panel, = entry['groups_data']['F115W']['panels'].values()
            self.assertEqual(entry['groups'], ['F115W'])
            self.assertEqual(panel['image'], 'science')
            self.assertNotIn('segmentation', panel)
            self.assertNotIn('unrelated', doc['resources'])
            self.assertNotIn('archive', doc['roots'])
            meta = json.loads((product / doc['resources'][panel['metadata']]['relative']).read_text())
            self.assertEqual(meta['status'], 'pending')
            self.assertNotIn('n_detections', meta)
            self.assertFalse((target / 'receipt.json').exists())

    def test_order_display_names_and_registered_cache_paths(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            e21 = root / 'epoch_0021.pt'
            e18 = root / 'epoch_0018.pt'
            torch.save({'epoch': 20}, e21)
            torch.save({'epoch': 17}, e18)
            archive = root / 'archive'
            archive.mkdir()
            (archive / e21.name).symlink_to(e21)
            result = {}
            with patch.dict('epoch_comparison.RUNS', {'sample': ('sky', 'Default label', (archive, root))}, clear=True):
                self.assertEqual(add_checkpoints(result, [checkpoint_spec(f'新版={e21}'), checkpoint_spec(str(e18))],
                                                 'sky', None), [21, 18])
            keys = list(result)
            self.assertEqual(keys[0], 'sample')
            self.assertTrue(keys[1].startswith('active_'))
            self.assertEqual(result[keys[0]], ('sky', '新版 · e21', archive / e21.name))
            self.assertEqual(result[keys[1]], ('sky', 'Default label · e18', e18))
            with self.assertRaisesRegex(ValueError, 'more than once'):
                add_checkpoints(result, [(None, e21)], 'sky', None)

    def test_epoch_check_and_missing_placeholder(self):
        with TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / 'last.pt'
            torch.save({'epoch': 37}, ckpt)
            with self.assertRaisesRegex(ValueError, 'expected e21, found e38'):
                add_checkpoints({}, [('Fusion', ckpt)], 'sky', 21, allow_missing=True)
            missing = ckpt.with_name('epoch_0021.pt')
            with self.assertRaises(FileNotFoundError):
                add_checkpoints({}, [('Replay', missing)], 'sky', 21)
            columns = {}
            self.assertEqual(add_checkpoints(columns, [('Replay', missing)], 'sky', 21, allow_missing=True), [21])
            self.assertEqual(list(columns.values()), [('sky', 'Replay · e21', None)])

    def test_renaming_columns_does_not_overwrite_earlier_catalog(self):
        with TemporaryDirectory() as tmp:
            product = Path(tmp)
            case = Case('sample', 'abell', 'F115W', 'sam', {}, None, None)
            base = {'roots': {}, 'experiments': [{'id': 'sample', 'experiment_id': 'sample',
                     'sam_group_title': 'Example', 'bands': ['F115W']}], 'default_experiment': 'sample'}
            tasks = []
            for key in ('one', 'two'):
                target = product / key
                atomic_json(target / 'receipt.json', {'metadata': {'catalogs': [], 'status': 'missing_checkpoint'}})
                tasks.append({'checkpoint': key, 'item': (case, 'original', None, None),
                              'target': target, 'provenance': {'params': {}}})
            first = publish(base, tasks, {'one': ('sky', 'First', None), 'two': ('sky', 'Second', None)},
                            product, comparisons_only=True)
            renamed = publish(base, tasks, {'one': ('sky', 'New label', None), 'two': ('sky', 'Second', None)},
                              product, comparisons_only=True)
            self.assertNotEqual(first, renamed)
            for path, expected in [(first, 'First'), (renamed, 'New label')]:
                panels = json.loads(path.read_text())['experiments'][0]['groups_data']['F115W']['panels']
                self.assertEqual([panel['run_label'] for panel in panels.values()], [expected, 'Second'])


if __name__ == '__main__':
    unittest.main()
