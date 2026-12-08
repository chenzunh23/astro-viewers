"""Embedded browser must use canonical code with historical data-only roots."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT/'src'), str(ROOT.parent)]
from legacy.hsctiles.browser_astro_viewer import AstroViewerBridge, DEFAULT_SOURCE, DEFAULT_WEB, DEFAULT_COMPARISON


class EmbeddedBridgeTests(unittest.TestCase):
    def test_child_command_uses_canonical_code_and_old_catalog(self):
        with TemporaryDirectory() as tmp:
            data = Path(tmp)
            bundle = data/'old-analysis-bundle'
            bundle.mkdir()
            with patch.dict('os.environ', {'CUDA_VISIBLE_DEVICES': '3'}), patch(
                    'legacy.hsctiles.browser_astro_viewer.subprocess.Popen') as spawn:
                spawn.return_value.poll.return_value = None
                bridge = AstroViewerBridge(bundle, data_root=data/'runtime')
                result = bridge.start({'experiments': ['sky_1109']})
                command = spawn.call_args.args[0]
                kwargs = spawn.call_args.kwargs
                self.assertEqual(command[3], str(DEFAULT_COMPARISON.resolve()))
                self.assertIn(str(bundle/'viewer_catalog.json'), command)
                self.assertIn(str(bundle/'epoch21_comparison'), command)
                self.assertEqual(kwargs['cwd'], DEFAULT_COMPARISON.resolve().parent)
                self.assertEqual(kwargs['env']['ASTRO_VIEWER_BUNDLE'], str(bundle))
                self.assertEqual(kwargs['env']['CUDA_VISIBLE_DEVICES'], '3')
                self.assertEqual(kwargs['env']['PYTHONPATH'].split(':')[0], str(DEFAULT_SOURCE.resolve()))
                self.assertTrue(Path(result['log']).is_relative_to(data/'runtime/logs'))
                self.assertEqual(bridge.start({'experiments': ['sky_1109']})['job'], result['job'])
                spawn.assert_called_once()

    def test_embedded_web_uses_release_and_read_only_attachment_fallback(self):
        with TemporaryDirectory() as tmp:
            data = Path(tmp)
            bundle = data/'old-analysis-bundle'
            bridge = AstroViewerBridge(bundle, data_root=data/'runtime')
            catalog = bridge.product/'catalogs'/('a'*24+'.json')
            catalog.parent.mkdir(parents=True)
            catalog.write_text(json.dumps({'roots': {}, 'resources': {}, 'experiments': []}))
            callback = Mock()
            class Handler:
                def do_GET(self):
                    callback(self.path)
                    self.close_connection = True
            request = SimpleNamespace(path='/astro-viewer/'+'a'*24+'/api/catalog?all=1', command='GET')
            with patch('astro_viewer.server.Application') as app, patch('astro_viewer.server.handler', return_value=Handler):
                bridge.serve(request)
            self.assertEqual(app.call_args.args[1], DEFAULT_WEB.resolve())
            self.assertEqual(app.call_args.args[2], data/'runtime/astro/embedded-state')
            self.assertEqual(app.call_args.kwargs['legacy_web'], bundle/'web')
            callback.assert_called_once_with('/api/catalog?all=1')
            self.assertTrue(request.close_connection)


if __name__ == '__main__':
    unittest.main()
