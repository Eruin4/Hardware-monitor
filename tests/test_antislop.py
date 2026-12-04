"""Offline fixtures and CLI contract tests; all credential data is fake."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/antislop.py'
FIXTURES = ROOT / 'tests/antislop'
spec = importlib.util.spec_from_file_location('antislop', SCRIPT)
antislop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(antislop)
CONFIG = json.loads(antislop.CONFIG.read_text())


class CheckerTests(unittest.TestCase):
    def test_fixture_for_every_rule(self):
        expected = {r['id'] for r in CONFIG['rules']}
        self.assertEqual({p.stem for p in (FIXTURES / 'flag').iterdir()}, expected)
        for path in sorted((FIXTURES / 'flag').iterdir()):
            with self.subTest(rule=path.stem):
                findings = antislop.scan(path, CONFIG)
                self.assertIn(path.stem, {f['rule'] for f in findings})
                self.assertTrue(all(f['line'] > 0 for f in findings))
                for finding in findings:
                    error = finding['rule'].startswith(('stub-body', 'hardcoded-secret'))
                    self.assertEqual(finding['severity'], 'error' if error else 'warning')

    def test_clean_fixtures(self):
        for path in sorted((FIXTURES / 'clean').iterdir()):
            with self.subTest(path=path.name):
                self.assertEqual(antislop.scan(path, CONFIG), [])

    def cli(self, path, *options):
        return subprocess.run([sys.executable, str(SCRIPT), str(path), *options],
                              text=True, capture_output=True, check=False)

    def test_cli_severity_and_json(self):
        for name, status in [('clean/constraints.c', 0), ('flag/step-comment.sh', 0),
                             ('flag/stub-body-c.c', 1), ('flag/hardcoded-secret.sh', 1)]:
            with self.subTest(name=name):
                result = self.cli(FIXTURES / name, '--json')
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertIsInstance(json.loads(result.stdout), list)
        result = self.cli(FIXTURES / 'flag/step-comment.sh')
        self.assertRegex(result.stdout, r'^step-comment.sh:1:step-comment:')

    def test_secret_output_never_contains_values(self):
        fake = 'fake-credential-for-offline-tests-only'
        samples = [('sample.c', 'const char *password = "' + fake + '";'),
                   ('sample.sh', 'PASSWORD=' + fake),
                   ('sample.c', '#define API_KEY "' + fake + '"'),
                   ('sample.sh', "cat <<'DATA'\nTOKEN=" + fake + '\nDATA\n')]
        with tempfile.TemporaryDirectory() as tmp:
            for name, source in samples:
                path = Path(tmp) / name
                path.write_text(source + '\n')
                for options in [(), ('--json',)]:
                    result = self.cli(path, *options)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertNotIn(fake, result.stdout + result.stderr)
                    self.assertIn('assigned-credential' if 'define' not in source else 'defined-credential', result.stdout)

    def test_inline_ignore_and_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sample.c'
            path.write_text('int stub(void) { return 0; } // antislop: ignore Interface hook.\n'
                            'const char *s = "// TODO should work";\n'
                            'int next(int x) { return x + 1; }\n')
            self.assertEqual(antislop.scan(path, CONFIG), [])
            path = Path(tmp) / 'sample.sh'
            path.write_text('echo "# TODO should work"\n'
                            'read_settings || true # antislop: ignore The caller already logged it.\n')
            self.assertEqual(antislop.scan(path, CONFIG), [])

    def test_config_exclusions_and_severity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ['generated', 'vendor', 'local']:
                (root / name).mkdir()
                (root / name / 'sample.sh').write_text('read_settings || true\n')
            config = copy.deepcopy(CONFIG)
            config['exclude'].append('generated/**')
            next(r for r in config['rules'] if r['id'] == 'silent-fallback')['severity'] = 'error'
            findings = antislop.scan(root, config)
            self.assertEqual([(f['file'], f['severity']) for f in findings], [('local/sample.sh', 'error')])
            next(r for r in config['rules'] if r['id'] == 'silent-fallback')['exclude'] = ['local/**']
            self.assertEqual(antislop.scan(root, config), [])

    def test_multiline_and_line_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sample.c'
            path.write_text('\n\n/* Step 2: calculate\n * value\n */\nint x;\n'
                            'int unused(void) {\n return 0;\n}\n')
            findings = antislop.scan(path, CONFIG)
            self.assertEqual([(f['rule'], f['line']) for f in findings],
                             [('step-comment', 3), ('stub-body-c', 7)])
            path = Path(tmp) / 'sample.sh'
            path.write_text('read_settings \\\n || true\n')
            self.assertEqual(antislop.scan(path, CONFIG)[0]['line'], 2)

    def test_skips_binaries_but_rejects_invalid_source_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'hardware-dashboard').write_bytes(b'\x7fELF\x00\xff')
            result = self.cli(root, '--json')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), [])
            (root / 'invalid.c').write_bytes(b'\xff')
            result = self.cli(root)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn('Traceback', result.stderr)

    def test_invalid_input_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / 'missing'
            self.assertEqual(self.cli(missing).returncode, 2)
            target = Path(tmp) / 'sample.sh'
            target.write_text('read_settings || true\n')
            (Path(tmp) / 'link.sh').symlink_to(target)
            self.assertEqual(self.cli(Path(tmp) / 'link.sh').returncode, 2)
            self.assertEqual(len(antislop.scan(Path(tmp), CONFIG)), 1)
            config = Path(tmp) / 'bad.json'
            config.write_text('{"rules": ["invalid"]}')
            result = self.cli(target, '--config', str(config))
            self.assertEqual(result.returncode, 2)
            self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
