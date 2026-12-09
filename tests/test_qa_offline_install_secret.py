"""Synthetic credential input and buffer cleanup checks; no real credentials."""
import io
import unittest
from unittest.mock import Mock

from qa_offline_install_secret import review_ingress

SYNTHETIC = b'0123456789abcdef' * 4


class SecretTests(unittest.TestCase):
    def test_valid_once_and_buffer_cleared(self):
        observed = []

        def consumer(view):
            self.assertTrue(view.readonly)
            self.assertEqual(view, SYNTHETIC)
            observed.append(view)

        self.assertEqual(review_ingress(io.BytesIO(SYNTHETIC), consumer),
                         'ingress-consumer-returned-held')
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0], bytes(64))

    def test_invalid_lengths_and_characters(self):
        for value in (b'', SYNTHETIC[:-1], SYNTHETIC + b'\n',
                      SYNTHETIC + b'0' * 10000, b'G' * 64, b'\x00' * 64):
            with self.subTest(length=len(value)):
                consumer = Mock()
                self.assertEqual(review_ingress(io.BytesIO(value), consumer),
                                 'invalid-ingress-held')
                consumer.assert_not_called()

    def test_read_failure_is_held(self):
        stream = Mock()
        stream.readinto.side_effect = OSError('synthetic failure')
        consumer = Mock()
        self.assertEqual(review_ingress(stream, consumer),
                         'ingress-uncertain-held')
        consumer.assert_not_called()

    def test_consumer_failure_is_held_and_wiped(self):
        observed = []

        def consumer(view):
            observed.append(view)
            raise RuntimeError('synthetic failure')

        self.assertEqual(review_ingress(io.BytesIO(SYNTHETIC), consumer),
                         'ingress-uncertain-held')
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0], bytes(64))

    def test_short_reads(self):
        class Chunked(io.BytesIO):
            def readinto(self, view):
                return super().readinto(view[:3])

        consumer = Mock()
        self.assertEqual(review_ingress(Chunked(SYNTHETIC), consumer),
                         'ingress-consumer-returned-held')
        consumer.assert_called_once()
