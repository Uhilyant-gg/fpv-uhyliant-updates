import ast
import unittest
from pathlib import Path

TEXT = (Path(__file__).parent / 'update_helper.py').read_text(encoding='utf-8')


def _function(name):
    tree = ast.parse(TEXT)
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    scope = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'update_helper.py', 'exec'), scope)
    return scope[name]


class UpdateHelperVersionTests(unittest.TestCase):
    def test_versions_compare_as_numbers(self):
        key = _function('version_key')
        self.assertLess(key('2.0.9'), key('2.0.10'))
        self.assertEqual(key('2.0.42-test'), (2, 0, 42))
        self.assertIsNone(key('bad'))
        self.assertIsNone(key(None))

    def test_the_same_or_an_older_version_is_refused_before_anything_changes(self):
        self.assertIn('if wanted is None or (installed is not None and wanted <= installed):', TEXT)
        self.assertLess(TEXT.index('wanted <= installed'), TEXT.index('extract_verified_zip(pkg'))
        self.assertLess(TEXT.index('wanted <= installed'), TEXT.index('os.replace(cur, old)'))


if __name__ == '__main__':
    unittest.main()
