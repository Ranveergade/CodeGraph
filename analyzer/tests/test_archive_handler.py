"""Phase 3 tests: secure ZIP archive extraction."""
import dataclasses
import io
import os
import shutil
import stat
import struct
import tempfile
import warnings
import zipfile
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings

from analyzer.services import archive_handler
from analyzer.services.archive_handler import (
    ExtractionResult,
    extract_archive,
    find_effective_root,
)
from analyzer.services.github_errors import (
    ArchiveExtractionError,
    ArchiveLimitError,
    ArchiveUnsafeError,
    NoPythonFilesError,
)

MIB = 1024 * 1024


def _zip_info(
    name,
    *,
    compression=zipfile.ZIP_DEFLATED,
    external_attr=None,
    create_system=3,
):
    # Construct with a safe placeholder, then assign the filename directly so
    # Windows' ZipInfo separator normalization (os.sep -> '/') does not rewrite
    # raw backslash fixtures we need to test.
    info = zipfile.ZipInfo('placeholder.py', date_time=(2024, 1, 1, 0, 0, 0))
    info.filename = name
    info.orig_filename = name
    info.compress_type = compression
    info.create_system = create_system
    if external_attr is None:
        if name.endswith('/'):
            external_attr = (stat.S_IFDIR | 0o755) << 16
        else:
            external_attr = (stat.S_IFREG | 0o644) << 16
    info.external_attr = external_attr
    return info


def build_zip(info_data_pairs):
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        # Duplicate-name fixtures are intentionally created to test rejection.
        warnings.simplefilter('ignore', UserWarning)
        with zipfile.ZipFile(
            buffer, 'w', compression=zipfile.ZIP_DEFLATED
        ) as zf:
            for info, data in info_data_pairs:
                zf.writestr(info, data)
    return buffer.getvalue()


def make_zip(pairs, *, compression=zipfile.ZIP_DEFLATED):
    return build_zip(
        [(_zip_info(name, compression=compression), data) for name, data in pairs]
    )


def patch_zip_flag_bits(data, bits):
    """Set general-purpose flag bits in local and central headers."""
    patched = bytearray(data)
    for signature, offset in ((b'PK\x03\x04', 6), (b'PK\x01\x02', 8)):
        position = 0
        while True:
            index = patched.find(signature, position)
            if index == -1:
                break
            current = struct.unpack_from('<H', patched, index + offset)[0]
            struct.pack_into('<H', patched, index + offset, current | bits)
            position = index + 4
    return bytes(patched)


class ArchiveTestCase(SimpleTestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='cg_archive_test_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.dest = os.path.join(self.base, 'dest')
        os.makedirs(self.dest)
        self.zip_dir = os.path.join(self.base, 'zips')
        os.makedirs(self.zip_dir)

    def write_zip(self, data, name='input.zip'):
        path = os.path.join(self.zip_dir, name)
        with open(path, 'wb') as handle:
            handle.write(data)
        return path

    def extract(self, data):
        return extract_archive(self.write_zip(data), self.dest)

    def assertDestEmpty(self):
        self.assertEqual(os.listdir(self.dest), [])


class ArchiveSuccessTests(ArchiveTestCase):
    def test_extracts_only_python_files_with_exact_contents_and_counts(self):
        app_source = b'def main():\n    return 1\n'
        data = make_zip([
            ('pkg/__init__.py', b''),
            ('pkg/app.py', app_source),
            ('README.md', b'# docs'),
            ('pkg/data.json', b'{}'),
            ('assets/logo.png', b'\x89PNG\r\n'),
        ])

        result = self.extract(data)

        self.assertIsInstance(result, ExtractionResult)
        self.assertEqual(result.extract_dir, os.path.realpath(self.dest))
        self.assertEqual(result.file_count, 2)
        self.assertEqual(result.extracted_bytes, len(app_source))

        with open(os.path.join(self.dest, 'pkg', 'app.py'), 'rb') as handle:
            self.assertEqual(handle.read(), app_source)
        with open(os.path.join(self.dest, 'pkg', '__init__.py'), 'rb') as handle:
            self.assertEqual(handle.read(), b'')
        self.assertFalse(os.path.exists(os.path.join(self.dest, 'README.md')))
        self.assertFalse(
            os.path.exists(os.path.join(self.dest, 'pkg', 'data.json'))
        )
        self.assertFalse(os.path.exists(os.path.join(self.dest, 'assets')))

    def test_extraction_result_is_frozen(self):
        result = self.extract(make_zip([('a.py', b'x = 1\n')]))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result.file_count = 99

    def test_wrapper_directory_can_be_unwrapped_with_effective_root(self):
        data = make_zip([
            ('repo-main/pkg/__init__.py', b''),
            ('repo-main/mod.py', b'value = 1\n'),
            ('repo-main/README.md', b'ignored'),
        ])

        result = self.extract(data)

        self.assertEqual(os.listdir(self.dest), ['repo-main'])
        root = find_effective_root(result.extract_dir)
        self.assertEqual(
            root, os.path.join(os.path.realpath(self.dest), 'repo-main')
        )
        self.assertTrue(os.path.isfile(os.path.join(root, 'mod.py')))
        self.assertFalse(os.path.exists(os.path.join(root, 'README.md')))

    def test_flat_archive_effective_root_is_extract_dir(self):
        result = self.extract(make_zip([
            ('a.py', b'a = 1\n'),
            ('b.py', b'b = 2\n'),
        ]))
        self.assertEqual(find_effective_root(result.extract_dir), result.extract_dir)
        self.assertEqual(result.file_count, 2)

    def test_empty_init_file_is_extracted_and_counted(self):
        result = self.extract(make_zip([('pkg/__init__.py', b'')]))

        self.assertEqual(result.file_count, 1)
        self.assertEqual(result.extracted_bytes, 0)
        init_path = os.path.join(self.dest, 'pkg', '__init__.py')
        self.assertTrue(os.path.isfile(init_path))
        self.assertEqual(os.path.getsize(init_path), 0)

    def test_uppercase_py_extension_is_not_treated_as_python(self):
        with self.assertRaises(NoPythonFilesError) as ctx:
            self.extract(make_zip([('MODULE.PY', b'x = 1\n')]))

        self.assertEqual(ctx.exception.code, 'no_python_files')
        self.assertDestEmpty()

    def test_uppercase_py_is_skipped_when_real_python_file_exists(self):
        result = self.extract(make_zip([
            ('real.py', b'x = 1\n'),
            ('UPPER.PY', b'y = 2\n'),
        ]))

        self.assertEqual(result.file_count, 1)
        self.assertEqual(result.extracted_bytes, len(b'x = 1\n'))
        self.assertTrue(os.path.isfile(os.path.join(self.dest, 'real.py')))
        self.assertFalse(os.path.exists(os.path.join(self.dest, 'UPPER.PY')))

    def test_non_python_only_archive_raises_no_python_files(self):
        with self.assertRaises(NoPythonFilesError):
            self.extract(make_zip([
                ('README.md', b'hello'),
                ('image.png', b'\x89PNG'),
                ('data.json', b'{}'),
            ]))
        self.assertDestEmpty()

    def test_empty_zip_raises_no_python_files(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w'):
            pass
        with self.assertRaises(NoPythonFilesError):
            self.extract(buffer.getvalue())
        self.assertDestEmpty()

    def test_stored_and_deflated_compression_both_supported(self):
        data = build_zip([
            (_zip_info('stored.py', compression=zipfile.ZIP_STORED), b'a = 1\n'),
            (_zip_info('deflated.py', compression=zipfile.ZIP_DEFLATED), b'b = 2\n'),
        ])
        result = self.extract(data)
        self.assertEqual(result.file_count, 2)
        with open(os.path.join(self.dest, 'stored.py'), 'rb') as handle:
            self.assertEqual(handle.read(), b'a = 1\n')
        with open(os.path.join(self.dest, 'deflated.py'), 'rb') as handle:
            self.assertEqual(handle.read(), b'b = 2\n')

    def test_explicit_directory_entries_are_allowed(self):
        data = build_zip([
            (_zip_info('pkg/'), b''),
            (_zip_info('pkg/sub/'), b''),
            (_zip_info('pkg/__init__.py'), b''),
            (_zip_info('pkg/sub/mod.py'), b'x = 1\n'),
        ])
        result = self.extract(data)
        self.assertEqual(result.file_count, 2)
        self.assertTrue(os.path.isfile(os.path.join(self.dest, 'pkg', 'sub', 'mod.py')))

    def test_explicit_directory_entry_after_child_file_is_allowed(self):
        data = build_zip([
            (_zip_info('pkg/sub/mod.py'), b'x = 1\n'),
            (_zip_info('pkg/'), b''),
            (_zip_info('pkg/sub/'), b''),
        ])
        result = self.extract(data)
        self.assertEqual(result.file_count, 1)
        self.assertTrue(os.path.isfile(os.path.join(self.dest, 'pkg', 'sub', 'mod.py')))


class ArchivePathValidationTests(ArchiveTestCase):
    MALICIOUS_FILE_NAMES = [
        '../evil.py',
        'pkg/../../evil.py',
        '..\\evil.py',
        '/abs/evil.py',
        '/evil.py',
        'C:/evil.py',
        'C:\\evil.py',
        'a:stream.py',
        './evil.py',
        'pkg/./evil.py',
        'pkg//evil.py',
        'a//b.py',
        'bad\x01name.py',
        'bad\x1fname.py',
        'bad\nname.py',
        'bad\rname.py',
        'bad\x7fname.py',
        'trailing./evil.py',
        'pkg/trailing /evil.py',
        'evil.py.',
        'evil.py ',
        'less<.py',
        'greater>.py',
        'quote".py',
        'pipe|.py',
        'question?.py',
        'star*.py',
        'CON.py',
        'con.py',
        'NUL.txt',
        'PRN.py',
        'AUX/x.py',
        'COM1.py',
        'com9/x.py',
        'LPT1.py',
        'lpt9/x.py',
        '%2e%2e/evil.py',
        'pkg/%2e%2e/evil.py',
        'a%2fb.py',
        'a%5cb.py',
        '%2E%2E/evil.py',
    ]

    def test_unsafe_file_names_rejected_before_extraction(self):
        for bad_name in self.MALICIOUS_FILE_NAMES:
            with self.subTest(name=bad_name):
                data = make_zip([
                    ('ok.py', b'print("must not be extracted")\n'),
                    (bad_name, b'evil'),
                ])
                with self.assertRaises(ArchiveUnsafeError) as ctx:
                    self.extract(data)
                self.assertEqual(ctx.exception.code, 'archive_unsafe')
                self.assertDestEmpty()

    def test_unsafe_directory_names_rejected_before_extraction(self):
        bad_dirs = [
            '../',
            'pkg/../',
            '..\\dir/',
            '/abs/',
            'C:/abs/',
            'bad./',
            'bad /',
            'pkg//',
            'bad\x01dir/',
            'CON/',
            '%2e%2e/',
        ]
        for bad_name in bad_dirs:
            with self.subTest(name=bad_name):
                data = build_zip([
                    (_zip_info('ok.py'), b'print(1)\n'),
                    (_zip_info(bad_name), b''),
                ])
                with self.assertRaises(ArchiveUnsafeError):
                    self.extract(data)
                self.assertDestEmpty()

    def test_validate_member_path_rejects_nul_character(self):
        info = SimpleNamespace(filename='bad\x00name.py')
        with self.assertRaises(ArchiveUnsafeError):
            archive_handler._validate_member_path(info, 512)

    def test_validate_member_path_rejects_backslashes(self):
        # On Windows, zipfile normalizes raw backslashes to '/' before our
        # validator sees filenames; test the validator rule directly so it is
        # covered on every platform.
        for name in ('pkg\\evil.py', '..\\evil.py', 'a\\b\\c.py'):
            with self.subTest(name=name):
                info = SimpleNamespace(filename=name)
                with self.assertRaises(ArchiveUnsafeError):
                    archive_handler._validate_member_path(info, 512)

    @override_settings(GITHUB_IMPORT_MAX_PATH_LENGTH=20)
    def test_path_length_boundary(self):
        accepted_name = 'a' * 17 + '.py'
        self.assertEqual(len(accepted_name), 20)
        result = self.extract(make_zip([(accepted_name, b'x = 1\n')]))
        self.assertEqual(result.file_count, 1)
        self.assertTrue(os.path.isfile(os.path.join(self.dest, accepted_name)))

    @override_settings(GITHUB_IMPORT_MAX_PATH_LENGTH=20)
    def test_path_length_one_over_limit_rejected(self):
        rejected_name = 'a' * 18 + '.py'
        self.assertEqual(len(rejected_name), 21)
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(make_zip([(rejected_name, b'x = 1\n')]))
        self.assertDestEmpty()

    @override_settings(GITHUB_IMPORT_MAX_PATH_LENGTH=1000)
    def test_segment_byte_length_boundary(self):
        accepted_name = 'a' * 252 + '.py'
        self.assertEqual(len(accepted_name.encode('utf-8')), 255)
        result = self.extract(make_zip([(accepted_name, b'x = 1\n')]))
        self.assertEqual(result.file_count, 1)
        self.assertTrue(os.path.isfile(os.path.join(self.dest, accepted_name)))

    @override_settings(GITHUB_IMPORT_MAX_PATH_LENGTH=1000)
    def test_segment_byte_length_over_limit_rejected(self):
        rejected_name = 'a' * 253 + '.py'
        self.assertEqual(len(rejected_name.encode('utf-8')), 256)
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(make_zip([(rejected_name, b'x = 1\n')]))
        self.assertDestEmpty()

    @override_settings(GITHUB_IMPORT_MAX_PATH_LENGTH=2000)
    def test_path_depth_boundary_at_fifty_segments(self):
        name = '/'.join(['d'] * 49 + ['mod.py'])
        result = self.extract(make_zip([(name, b'x = 1\n')]))
        self.assertEqual(result.file_count, 1)
        expected = os.path.join(self.dest, *(['d'] * 49 + ['mod.py']))
        self.assertTrue(os.path.isfile(expected))

    @override_settings(GITHUB_IMPORT_MAX_PATH_LENGTH=2000)
    def test_path_depth_over_fifty_segments_rejected(self):
        name = '/'.join(['d'] * 50 + ['mod.py'])
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(make_zip([(name, b'x = 1\n')]))
        self.assertDestEmpty()


class ArchiveTypeAndConflictTests(ArchiveTestCase):
    def test_symlink_entries_skipped_while_regular_files_and_dirs_extract(self):
        source = b'def run():\n    return 1\n'
        symlink_mode = (stat.S_IFLNK | 0o777) << 16
        data = build_zip([
            (_zip_info('pkg/', external_attr=(stat.S_IFDIR | 0o755) << 16), b''),
            (_zip_info('pkg/app.py'), source),
            (_zip_info('pkg/README.md'), b'ignored'),
            (
                _zip_info(
                    'tests/certs/valid/ca',
                    external_attr=symlink_mode,
                ),
                b'../expired/ca',
            ),
            (
                _zip_info('pkg/link.py', external_attr=symlink_mode),
                b'../outside.py',
            ),
        ])

        with self.assertLogs(
            'analyzer.services.archive_handler', level='WARNING'
        ) as captured:
            result = self.extract(data)

        self.assertEqual(result.file_count, 1)
        self.assertEqual(result.extracted_bytes, len(source))
        self.assertEqual(os.listdir(self.dest), ['pkg'])
        self.assertEqual(os.listdir(os.path.join(self.dest, 'pkg')), ['app.py'])
        self.assertFalse(
            os.path.lexists(os.path.join(self.dest, 'pkg', 'link.py'))
        )
        self.assertFalse(
            os.path.lexists(
                os.path.join(self.dest, 'tests', 'certs', 'valid', 'ca')
            )
        )
        log_text = '\n'.join(captured.output)
        self.assertIn('tests/certs/valid/ca', log_text)
        self.assertIn('pkg/link.py', log_text)
        self.assertIn('S_IFLNK', log_text)
        self.assertIn('0o120000', log_text)
        self.assertEqual(log_text.count('0o120000'), 2)

    def test_symlink_only_archive_raises_no_python_files(self):
        symlink = _zip_info(
            'link.py',
            external_attr=(stat.S_IFLNK | 0o777) << 16,
        )
        data = build_zip([(symlink, b'../target.py')])

        with self.assertLogs(
            'analyzer.services.archive_handler', level='WARNING'
        ):
            with self.assertRaises(NoPythonFilesError):
                self.extract(data)
        self.assertDestEmpty()

    def test_symlink_path_traversal_still_rejected_before_skip(self):
        symlink = _zip_info(
            '../evil.py',
            external_attr=(stat.S_IFLNK | 0o777) << 16,
        )
        data = build_zip([
            (_zip_info('ok.py'), b'x = 1\n'),
            (symlink, b'target'),
        ])
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(data)
        self.assertDestEmpty()

    def test_symlink_directory_entry_rejected(self):
        symlink_dir = _zip_info(
            'linkdir/',
            external_attr=(stat.S_IFLNK | 0o777) << 16,
        )
        data = build_zip([
            (_zip_info('ok.py'), b'x = 1\n'),
            (symlink_dir, b''),
        ])
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(data)
        self.assertDestEmpty()

    def test_symlink_duplicate_and_file_directory_conflicts_rejected(self):
        symlink_mode = (stat.S_IFLNK | 0o777) << 16
        cases = [
            [
                (_zip_info('ok.py'), b'x = 1\n'),
                (
                    _zip_info('ok.py', external_attr=symlink_mode),
                    b'target',
                ),
            ],
            [
                (
                    _zip_info('linkdir', external_attr=symlink_mode),
                    b'target',
                ),
                (_zip_info('linkdir/mod.py'), b'x = 1\n'),
            ],
        ]
        with mock.patch(
            'analyzer.services.archive_handler.logger.warning'
        ) as warning_mock:
            for pairs in cases:
                with self.subTest(pairs=[info.filename for info, _ in pairs]):
                    data = build_zip(pairs)
                    with self.assertRaises(ArchiveUnsafeError):
                        self.extract(data)
                    self.assertDestEmpty()
        warning_mock.assert_called_once()

    def test_encrypted_symlink_entry_still_rejected(self):
        symlink = _zip_info(
            'link.py',
            external_attr=(stat.S_IFLNK | 0o777) << 16,
        )
        base_data = build_zip([
            (symlink, b'target'),
            (_zip_info('ok.py'), b'x = 1\n'),
        ])
        data = patch_zip_flag_bits(base_data, 0x1)
        with self.assertRaises(ArchiveExtractionError) as ctx:
            self.extract(data)
        self.assertEqual(ctx.exception.code, 'archive_extraction_failed')
        self.assertDestEmpty()

    def test_special_file_types_rejected(self):
        special_modes = [
            stat.S_IFIFO | 0o644,
            stat.S_IFCHR | 0o644,
            stat.S_IFBLK | 0o644,
            stat.S_IFSOCK | 0o644,
        ]
        for mode in special_modes:
            with self.subTest(mode=oct(mode)):
                info = _zip_info('special.py', external_attr=mode << 16)
                data = build_zip([
                    (_zip_info('ok.py'), b'x = 1\n'),
                    (info, b'data'),
                ])
                with self.assertRaises(ArchiveUnsafeError):
                    self.extract(data)
                self.assertDestEmpty()

    def test_directory_mode_on_regular_filename_rejected(self):
        info = _zip_info(
            'fake.py',
            external_attr=(stat.S_IFDIR | 0o755) << 16,
        )
        data = build_zip([
            (_zip_info('ok.py'), b'x = 1\n'),
            (info, b''),
        ])
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(data)
        self.assertDestEmpty()

    def test_regular_mode_on_directory_name_rejected(self):
        info = _zip_info(
            'dir/',
            external_attr=(stat.S_IFREG | 0o644) << 16,
        )
        data = build_zip([
            (_zip_info('ok.py'), b'x = 1\n'),
            (info, b''),
        ])
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(data)
        self.assertDestEmpty()

    def test_directory_entry_with_content_rejected(self):
        info = _zip_info('dir/')
        data = build_zip([
            (_zip_info('ok.py'), b'x = 1\n'),
            (info, b'not empty'),
        ])
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(data)
        self.assertDestEmpty()

    def test_encrypted_flag_rejected(self):
        base_data = make_zip([('secret.py', b'print(1)\n')])
        for bits in (0x1, 0x40):
            with self.subTest(bits=hex(bits)):
                data = patch_zip_flag_bits(base_data, bits)
                with self.assertRaises(ArchiveExtractionError) as ctx:
                    self.extract(data)
                self.assertEqual(ctx.exception.code, 'archive_extraction_failed')
                self.assertDestEmpty()

    def test_unsupported_compression_rejected(self):
        methods = [zipfile.ZIP_BZIP2]
        if hasattr(zipfile, 'ZIP_LZMA'):
            methods.append(zipfile.ZIP_LZMA)
        for method in methods:
            with self.subTest(method=method):
                data = make_zip(
                    [('a.py', b'x = 1\n')],
                    compression=method,
                )
                with self.assertRaises(ArchiveExtractionError) as ctx:
                    self.extract(data)
                self.assertEqual(ctx.exception.code, 'archive_extraction_failed')
                self.assertDestEmpty()

    def test_duplicate_exact_entry_rejected(self):
        data = build_zip([
            (_zip_info('dup.py'), b'x = 1\n'),
            (_zip_info('ok.py'), b'y = 2\n'),
            (_zip_info('dup.py'), b'z = 3\n'),
        ])
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(data)
        self.assertDestEmpty()

    def test_casefold_duplicate_files_and_directories_rejected(self):
        cases = [
            [('A.py', b'x = 1\n'), ('a.py', b'y = 2\n')],
            [('Pkg/mod.py', b'x = 1\n'), ('pkg/mod.py', b'y = 2\n')],
        ]
        for pairs in cases:
            with self.subTest(pairs=pairs):
                with self.assertRaises(ArchiveUnsafeError):
                    self.extract(make_zip(pairs))
                self.assertDestEmpty()

        data = build_zip([
            (_zip_info('ok.py'), b'x = 1\n'),
            (_zip_info('Dir/'), b''),
            (_zip_info('dir/'), b''),
        ])
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(data)
        self.assertDestEmpty()

    def test_file_and_directory_conflicts_rejected(self):
        cases = [
            [('a.py', b'x = 1\n'), ('a.py/b.py', b'y = 2\n')],
            [('a.py/b.py', b'y = 2\n'), ('a.py', b'x = 1\n')],
            [('a', b'data'), ('a/b.py', b'y = 2\n')],
        ]
        for pairs in cases:
            with self.subTest(pairs=pairs):
                with self.assertRaises(ArchiveUnsafeError):
                    self.extract(make_zip(pairs))
                self.assertDestEmpty()

        data = build_zip([
            (_zip_info('ok.py'), b'x = 1\n'),
            (_zip_info('dir/'), b''),
            (_zip_info('dir'), b'file content'),
        ])
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(data)
        self.assertDestEmpty()

    def test_duplicate_explicit_directory_entry_rejected(self):
        data = build_zip([
            (_zip_info('ok.py'), b'x = 1\n'),
            (_zip_info('dir/'), b''),
            (_zip_info('dir/'), b''),
        ])
        with self.assertRaises(ArchiveUnsafeError):
            self.extract(data)
        self.assertDestEmpty()

    def test_corrupt_and_truncated_zips_rejected(self):
        valid = make_zip([('a.py', b'x = 1\n')])
        cases = [b'not a zip at all', valid[:len(valid) // 2]]
        for payload in cases:
            with self.subTest(payload=payload[:12]):
                with self.assertRaises(ArchiveExtractionError) as ctx:
                    self.extract(payload)
                self.assertEqual(ctx.exception.code, 'archive_extraction_failed')
                self.assertDestEmpty()


class ArchiveLimitTests(ArchiveTestCase):
    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=2,
        GITHUB_IMPORT_MAX_FILES=10,
    )
    def test_entry_cap_counts_all_entries_including_non_python(self):
        data = make_zip([
            ('a.py', b'x = 1\n'),
            ('README.md', b'hello'),
            ('notes.txt', b'notes'),
        ])
        with self.assertRaises(ArchiveLimitError) as ctx:
            self.extract(data)
        self.assertEqual(ctx.exception.code, 'archive_limit_exceeded')
        self.assertDestEmpty()

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=3,
        GITHUB_IMPORT_MAX_FILES=10,
    )
    def test_entry_cap_boundary_allows_exact_count(self):
        data = make_zip([
            ('a.py', b'x = 1\n'),
            ('README.md', b'hello'),
            ('notes.txt', b'notes'),
        ])
        result = self.extract(data)
        self.assertEqual(result.file_count, 1)
        self.assertEqual(os.listdir(self.dest), ['a.py'])

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=1,
        GITHUB_IMPORT_MAX_FILES=10,
    )
    def test_entry_cap_counts_skipped_symlinks(self):
        data = build_zip([
            (_zip_info('ok.py'), b'x = 1\n'),
            (
                _zip_info(
                    'link.py',
                    external_attr=(stat.S_IFLNK | 0o777) << 16,
                ),
                b'target',
            ),
        ])
        with self.assertRaises(ArchiveLimitError) as ctx:
            self.extract(data)
        self.assertEqual(ctx.exception.code, 'archive_limit_exceeded')
        self.assertDestEmpty()

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=1,
        GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES=10,
        GITHUB_IMPORT_MAX_EXTRACTED_BYTES=10,
    )
    def test_skipped_symlinks_do_not_count_toward_python_file_or_size_limits(self):
        data = build_zip([
            (_zip_info('ok.py'), b'x = 1\n'),
            (
                _zip_info(
                    'link.py',
                    external_attr=(stat.S_IFLNK | 0o777) << 16,
                ),
                b'target-path-longer-than-limit',
            ),
            (
                _zip_info(
                    'tests/certs/valid/ca',
                    external_attr=(stat.S_IFLNK | 0o777) << 16,
                ),
                b'../expired/ca',
            ),
        ])
        with self.assertLogs(
            'analyzer.services.archive_handler', level='WARNING'
        ):
            result = self.extract(data)
        self.assertEqual(result.file_count, 1)
        self.assertEqual(result.extracted_bytes, len(b'x = 1\n'))
        self.assertEqual(os.listdir(self.dest), ['ok.py'])
        self.assertFalse(os.path.lexists(os.path.join(self.dest, 'link.py')))
        self.assertFalse(
            os.path.lexists(
                os.path.join(self.dest, 'tests', 'certs', 'valid', 'ca')
            )
        )

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=1,
    )
    def test_python_file_cap_rejects_too_many_python_files(self):
        data = make_zip([
            ('a.py', b'x = 1\n'),
            ('b.py', b'y = 2\n'),
            ('README.md', b'hello'),
        ])
        with self.assertRaises(ArchiveLimitError):
            self.extract(data)
        self.assertDestEmpty()

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=1,
    )
    def test_python_file_cap_boundary_and_non_python_not_counted(self):
        data = make_zip([
            ('a.py', b'x = 1\n'),
            ('README.md', b'hello'),
            ('data.json', b'{}'),
        ])
        result = self.extract(data)
        self.assertEqual(result.file_count, 1)

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=10,
        GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES=10,
        GITHUB_IMPORT_MAX_EXTRACTED_BYTES=1000,
    )
    def test_single_file_declared_size_one_byte_over_rejected(self):
        with self.assertRaises(ArchiveLimitError):
            self.extract(make_zip([('big.py', b'x' * 11)]))
        self.assertDestEmpty()

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=10,
        GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES=10,
        GITHUB_IMPORT_MAX_EXTRACTED_BYTES=1000,
    )
    def test_single_file_size_boundary_and_non_python_exempt(self):
        data = make_zip([
            ('ok.py', b'x' * 10),
            ('big.txt', b'y' * 100),
        ])
        result = self.extract(data)
        self.assertEqual(result.file_count, 1)
        self.assertEqual(result.extracted_bytes, 10)
        self.assertFalse(os.path.exists(os.path.join(self.dest, 'big.txt')))

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=10,
        GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES=100,
        GITHUB_IMPORT_MAX_EXTRACTED_BYTES=15,
    )
    def test_total_extracted_size_over_limit_rejected(self):
        data = make_zip([
            ('a.py', b'x' * 8),
            ('b.py', b'y' * 8),
        ])
        with self.assertRaises(ArchiveLimitError):
            self.extract(data)
        self.assertDestEmpty()

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=10,
        GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES=100,
        GITHUB_IMPORT_MAX_EXTRACTED_BYTES=15,
    )
    def test_total_extracted_size_boundary_and_non_python_exempt(self):
        data = make_zip([
            ('a.py', b'x' * 7),
            ('b.py', b'y' * 8),
            ('big.txt', b'z' * 1000),
        ])
        result = self.extract(data)
        self.assertEqual(result.file_count, 2)
        self.assertEqual(result.extracted_bytes, 15)

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=10,
        GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES=5 * MIB,
        GITHUB_IMPORT_MAX_EXTRACTED_BYTES=10 * MIB,
        GITHUB_IMPORT_MAX_COMPRESSION_RATIO=100,
    )
    def test_compression_ratio_guard_rejects_bomb_at_one_mib_floor(self):
        data = make_zip(
            [('bomb.py', b'\x00' * MIB)],
            compression=zipfile.ZIP_DEFLATED,
        )
        with self.assertRaises(ArchiveLimitError) as ctx:
            self.extract(data)
        self.assertEqual(ctx.exception.code, 'archive_limit_exceeded')
        self.assertDestEmpty()

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=10,
        GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES=200_000,
        GITHUB_IMPORT_MAX_EXTRACTED_BYTES=200_000,
        GITHUB_IMPORT_MAX_COMPRESSION_RATIO=100,
    )
    def test_compression_ratio_guard_ignores_files_below_one_mib_floor(self):
        data = make_zip(
            [('small.py', b'#' * 100_000 + b'\n')],
            compression=zipfile.ZIP_DEFLATED,
        )
        result = self.extract(data)
        self.assertEqual(result.file_count, 1)
        self.assertEqual(result.extracted_bytes, 100_001)
        self.assertEqual(
            os.path.getsize(os.path.join(self.dest, 'small.py')), 100_001
        )

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=10,
        GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES=5 * MIB,
        GITHUB_IMPORT_MAX_EXTRACTED_BYTES=10 * MIB,
        GITHUB_IMPORT_MAX_COMPRESSION_RATIO=5000,
    )
    def test_high_configured_ratio_limit_allows_compressible_python_file(self):
        data = make_zip(
            [('zeros.py', b'\x00' * MIB)],
            compression=zipfile.ZIP_DEFLATED,
        )
        result = self.extract(data)
        self.assertEqual(result.file_count, 1)
        self.assertEqual(result.extracted_bytes, MIB)
        self.assertEqual(
            os.path.getsize(os.path.join(self.dest, 'zeros.py')), MIB
        )

    @override_settings(
        GITHUB_IMPORT_MAX_ENTRIES=10,
        GITHUB_IMPORT_MAX_FILES=10,
        GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES=100,
        GITHUB_IMPORT_MAX_EXTRACTED_BYTES=100,
        GITHUB_IMPORT_MAX_COMPRESSION_RATIO=1,
    )
    def test_non_python_entries_exempt_from_size_and_ratio_limits(self):
        data = make_zip([
            ('ok.py', b'x = 1\n'),
            ('zeros.txt', b'\x00' * (2 * MIB)),
        ])
        result = self.extract(data)
        self.assertEqual(result.file_count, 1)
        self.assertFalse(os.path.exists(os.path.join(self.dest, 'zeros.txt')))


class _FakeInfo:
    def __init__(self, file_size):
        self.file_size = file_size


class _FakeSource:
    def __init__(self, chunks):
        self.chunks = list(chunks)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self, amount=None):
        if not self.chunks:
            return b''
        return self.chunks.pop(0)


class _FakeZip:
    def __init__(self, chunks):
        self.chunks = chunks

    def open(self, info, mode='r'):
        return _FakeSource(self.chunks)


class ArchiveStreamingGuardTests(ArchiveTestCase):
    def test_streaming_per_file_byte_cap_rejects_beyond_declared_limit(self):
        base_real = os.path.realpath(self.dest)
        selected = [(_FakeInfo(100), ('a.py',))]
        limits = {'max_single': 10, 'max_total': 100}
        with self.assertRaises(ArchiveLimitError):
            archive_handler._extract_files(
                _FakeZip([b'x' * 20]), base_real, selected, limits
            )

    def test_streaming_total_byte_cap_spans_multiple_files(self):
        base_real = os.path.realpath(self.dest)
        selected = [
            (_FakeInfo(10), ('a.py',)),
            (_FakeInfo(10), ('b.py',)),
        ]
        limits = {'max_single': 100, 'max_total': 15}
        with self.assertRaises(ArchiveLimitError):
            archive_handler._extract_files(
                _FakeZip([b'x' * 10]), base_real, selected, limits
            )

    def test_streaming_size_mismatch_raises_extraction_error(self):
        base_real = os.path.realpath(self.dest)
        selected = [(_FakeInfo(3), ('a.py',))]
        limits = {'max_single': 100, 'max_total': 100}
        with self.assertRaises(ArchiveExtractionError):
            archive_handler._extract_files(
                _FakeZip([b'hello']), base_real, selected, limits
            )

    def test_extract_files_returns_result_for_valid_fake_stream(self):
        base_real = os.path.realpath(self.dest)
        selected = [(_FakeInfo(5), ('a.py',))]
        limits = {'max_single': 5, 'max_total': 5}
        result = archive_handler._extract_files(
            _FakeZip([b'abc', b'de']), base_real, selected, limits
        )
        self.assertEqual(result, ExtractionResult(base_real, 1, 5))
        with open(os.path.join(self.dest, 'a.py'), 'rb') as handle:
            self.assertEqual(handle.read(), b'abcde')


class ArchiveCleanupAndDestinationTests(ArchiveTestCase):
    def test_crc_failure_removes_all_extracted_files(self):
        broken_info = _zip_info(
            'broken.py', compression=zipfile.ZIP_STORED
        )
        data = build_zip([
            (_zip_info('first.py', compression=zipfile.ZIP_STORED), b'x = 1\n'),
            (broken_info, b'print("hello")\n'),
        ])
        corrupted = data.replace(
            b'print("hello")\n', b'print("jello")\n'
        )
        self.assertNotEqual(corrupted, data)

        with self.assertRaises(ArchiveExtractionError):
            self.extract(corrupted)
        self.assertDestEmpty()

    def test_corrupt_zip_missing_file_cleans_destination(self):
        with self.assertRaises(ArchiveExtractionError):
            extract_archive(
                os.path.join(self.base, 'does-not-exist.zip'), self.dest
            )
        self.assertDestEmpty()

    def test_missing_destination_is_programming_error_and_not_created(self):
        data = make_zip([('a.py', b'x = 1\n')])
        zip_path = self.write_zip(data)
        missing = os.path.join(self.base, 'missing-dest')
        with self.assertRaises(ValueError):
            extract_archive(zip_path, missing)
        self.assertFalse(os.path.exists(missing))

    def test_destination_that_is_a_file_raises_value_error(self):
        data = make_zip([('a.py', b'x = 1\n')])
        zip_path = self.write_zip(data)
        not_a_dir = os.path.join(self.base, 'not-a-dir')
        with open(not_a_dir, 'w', encoding='utf-8') as handle:
            handle.write('keep me')
        with self.assertRaises(ValueError):
            extract_archive(zip_path, not_a_dir)
        with open(not_a_dir, 'r', encoding='utf-8') as handle:
            self.assertEqual(handle.read(), 'keep me')

    def test_empty_destination_argument_raises_value_error(self):
        data = make_zip([('a.py', b'x = 1\n')])
        zip_path = self.write_zip(data)
        for bad_dest in ('', None):
            with self.subTest(destination=bad_dest):
                with self.assertRaises(ValueError):
                    extract_archive(zip_path, bad_dest)

    def test_non_empty_destination_is_untouched(self):
        sentinel = os.path.join(self.dest, 'keep.txt')
        with open(sentinel, 'w', encoding='utf-8') as handle:
            handle.write('existing work')
        nested = os.path.join(self.dest, 'nested')
        os.makedirs(nested)
        nested_file = os.path.join(nested, 'data.txt')
        with open(nested_file, 'w', encoding='utf-8') as handle:
            handle.write('nested work')

        data = make_zip([('a.py', b'x = 1\n')])
        zip_path = self.write_zip(data)
        with self.assertRaises(ValueError):
            extract_archive(zip_path, self.dest)

        self.assertEqual(
            sorted(os.listdir(self.dest)), ['keep.txt', 'nested']
        )
        with open(sentinel, 'r', encoding='utf-8') as handle:
            self.assertEqual(handle.read(), 'existing work')
        with open(nested_file, 'r', encoding='utf-8') as handle:
            self.assertEqual(handle.read(), 'nested work')

    def test_non_empty_destination_checked_before_opening_archive(self):
        sentinel = os.path.join(self.dest, 'keep.txt')
        with open(sentinel, 'w', encoding='utf-8') as handle:
            handle.write('existing work')
        with self.assertRaises(ValueError):
            extract_archive(
                os.path.join(self.base, 'missing.zip'), self.dest
            )
        self.assertEqual(os.listdir(self.dest), ['keep.txt'])

    def test_cleanup_failure_is_logged(self):
        target = os.path.join(self.dest, 'leftover.py')
        with open(target, 'w', encoding='utf-8') as handle:
            handle.write('x = 1')
        with mock.patch(
            'analyzer.services.archive_handler.os.unlink',
            side_effect=OSError('locked'),
        ), mock.patch(
            'analyzer.services.archive_handler.logger.warning'
        ) as warning:
            archive_handler._cleanup_directory(self.dest)
        warning.assert_called_once()
        self.assertTrue(os.path.exists(target))


class FindEffectiveRootTests(ArchiveTestCase):
    def test_empty_directory_returns_itself(self):
        self.assertEqual(find_effective_root(self.dest), self.dest)

    def test_single_file_returns_base_directory(self):
        open(os.path.join(self.dest, 'a.py'), 'w', encoding='utf-8').close()
        self.assertEqual(find_effective_root(self.dest), self.dest)

    def test_single_directory_is_unwrapped(self):
        repo = os.path.join(self.dest, 'repo')
        os.makedirs(repo)
        open(os.path.join(repo, 'a.py'), 'w', encoding='utf-8').close()
        self.assertEqual(find_effective_root(self.dest), repo)

    def test_macosx_metadata_is_ignored(self):
        repo = os.path.join(self.dest, 'repo')
        os.makedirs(repo)
        macosx = os.path.join(self.dest, '__MACOSX')
        os.makedirs(macosx)
        open(os.path.join(macosx, 'junk'), 'w', encoding='utf-8').close()
        self.assertEqual(find_effective_root(self.dest), repo)

    def test_only_macosx_metadata_returns_base(self):
        os.makedirs(os.path.join(self.dest, '__MACOSX'))
        self.assertEqual(find_effective_root(self.dest), self.dest)

    def test_multiple_entries_returns_base_directory(self):
        os.makedirs(os.path.join(self.dest, 'repo'))
        open(os.path.join(self.dest, 'top.py'), 'w', encoding='utf-8').close()
        self.assertEqual(find_effective_root(self.dest), self.dest)
