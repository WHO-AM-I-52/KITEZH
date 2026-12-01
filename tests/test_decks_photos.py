# -*- coding: utf-8 -*-
"""Тесты модуля фото площадок (decks/photos.py): без Flask и без БД."""
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks import photos

JPEG = b'\xff\xd8\xff\xe0' + b'0' * 100
PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 100


class FakeUpload:
    """Минимальная замена FileStorage: filename и read()."""

    def __init__(self, filename, data):
        self.filename = filename
        self._stream = io.BytesIO(data)

    def read(self, size=-1):
        return self._stream.read(size)


class DecksPhotosTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = os.path.join(self._tmp.name, 'photos')

    def _files(self):
        return os.listdir(self.dir) if os.path.isdir(self.dir) else []

    def test_saves_jpeg_under_random_name(self):
        name, err = photos.save_photo(
            FakeUpload('IMG_001.JPEG', JPEG), directory=self.dir)
        self.assertIsNone(err)
        self.assertRegex(name, r'^[0-9a-f]{32}\.jpg$')
        with open(os.path.join(self.dir, name), 'rb') as fh:
            self.assertEqual(fh.read(), JPEG)

    def test_saves_png(self):
        name, err = photos.save_photo(
            FakeUpload('plan.png', PNG), directory=self.dir)
        self.assertIsNone(err)
        self.assertRegex(name, r'^[0-9a-f]{32}\.png$')

    def test_two_uploads_get_different_names(self):
        a, _ = photos.save_photo(FakeUpload('a.jpg', JPEG), directory=self.dir)
        b, _ = photos.save_photo(FakeUpload('a.jpg', JPEG), directory=self.dir)
        self.assertNotEqual(a, b)
        self.assertEqual(len(self._files()), 2)

    def test_rejects_wrong_extension(self):
        name, err = photos.save_photo(
            FakeUpload('doc.pdf', JPEG), directory=self.dir)
        self.assertIsNone(name)
        self.assertIn('JPG', err)
        self.assertEqual(self._files(), [])

    def test_rejects_text_disguised_as_jpg(self):
        name, err = photos.save_photo(
            FakeUpload('x.jpg', b'hello world'), directory=self.dir)
        self.assertIsNone(name)
        self.assertIsNotNone(err)
        self.assertEqual(self._files(), [])

    def test_rejects_extension_content_mismatch(self):
        name, err = photos.save_photo(
            FakeUpload('x.png', JPEG), directory=self.dir)
        self.assertIsNone(name)
        self.assertIsNotNone(err)
        self.assertEqual(self._files(), [])

    def test_size_limit(self):
        data = b'\xff\xd8\xff' + b'0' * 7
        name, err = photos.save_photo(
            FakeUpload('ok.jpg', data), directory=self.dir, max_bytes=10)
        self.assertIsNone(err)
        self.assertIsNotNone(name)
        name, err = photos.save_photo(
            FakeUpload('big.jpg', data + b'0'), directory=self.dir,
            max_bytes=10)
        self.assertIsNone(name)
        self.assertIn('превышает', err)
        self.assertEqual(len(self._files()), 1)

    def test_default_limit_is_25_mb(self):
        self.assertEqual(photos.MAX_PHOTO_BYTES, 25 * 1024 * 1024)

    def test_no_file(self):
        for upload in (None, FakeUpload('', b'')):
            with self.subTest(upload=upload):
                name, err = photos.save_photo(upload, directory=self.dir)
                self.assertIsNone(name)
                self.assertEqual(err, 'Файл не выбран')

    def test_photo_abs_path_accepts_only_own_names(self):
        good = '0123456789abcdef0123456789abcdef.jpg'
        self.assertEqual(photos.photo_abs_path(good, directory=self.dir),
                         os.path.join(self.dir, good))
        for bad in (None, '', 'photo.jpg', '../x.jpg', '..\\..\\x.jpg',
                    '0123456789abcdef0123456789abcdef.gif',
                    '0123456789ABCDEF0123456789ABCDEF.jpg',
                    good + '/../x'):
            with self.subTest(bad=bad):
                self.assertIsNone(photos.photo_abs_path(bad, directory=self.dir))


if __name__ == '__main__':
    unittest.main()
