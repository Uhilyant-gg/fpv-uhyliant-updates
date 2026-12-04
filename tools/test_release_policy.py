import tempfile, unittest
from pathlib import Path
from release_policy import sha256_file, validate_min_version, validate_release_inputs, verify_sha256


class Tests(unittest.TestCase):
    def test_release_channels_and_prerelease_policy(self):
        self.assertTrue(validate_release_inputs('2.0.10', 'test', True))
        self.assertTrue(validate_release_inputs('2.0.10', 'stable', False))
        with self.assertRaises(ValueError):
            validate_release_inputs('2.0', 'stable', False)
        with self.assertRaises(ValueError):
            validate_release_inputs('2.0.10', 'other', True)
        with self.assertRaises(ValueError):
            validate_release_inputs('2.0.10', 'development', False)

    def test_minimum_version_is_a_version_no_higher_than_the_release(self):
        self.assertTrue(validate_min_version('', '2.0.42'))
        self.assertTrue(validate_min_version('2.0.42', '2.0.42'))
        self.assertTrue(validate_min_version('2.0.9', '2.0.42'))
        for bad in ('2.0.43', '3.0.0', '2.0', 'x', "2.0.1'); import os; ('"):
            with self.assertRaises(ValueError):
                validate_min_version(bad, '2.0.42')

    def test_build_release_refuses_a_bad_minimum_version(self):
        import subprocess, sys

        with tempfile.TemporaryDirectory() as t:
            pkg = Path(t) / 'p.zip'
            pkg.write_bytes(b'x')
            script = Path(__file__).with_name('build_release.py')
            run = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    '--channel',
                    'test',
                    '--version',
                    '2.0.42',
                    '--build',
                    '1',
                    '--package',
                    str(pkg),
                    '--base-url',
                    'https://example.invalid',
                    '--no-copy',
                    '--min-version',
                    '2.0.43',
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('minimum version', run.stderr)

    def test_the_workflow_never_puts_inputs_into_python_source(self):
        text = (Path(__file__).resolve().parents[1] / '.github/workflows/automated-ota.yml').read_text(encoding='utf-8')
        for line in text.splitlines():
            if 'python -c' in line:
                self.assertNotIn('$env:', line)
                self.assertNotIn('${{', line)

    def test_artifact_digest_verification(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / 'artifact'
            p.write_bytes(b'known artifact')
            digest = sha256_file(p)
            self.assertTrue(verify_sha256(p, digest))
            p.write_bytes(b'changed')
            self.assertFalse(verify_sha256(p, digest))
            self.assertFalse(verify_sha256(p, 'bad'))


if __name__ == '__main__':
    unittest.main()
