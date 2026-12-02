import io
import os
import threading
import unittest

from sarj_harness.channel import JsonlChannel
from sarj_harness.codec import encode
from sarj_harness.errors import HarnessError


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.read_fd, self.write_fd = os.pipe()
        self.out = io.StringIO()
        self.channel = JsonlChannel(self.read_fd, self.out)

    def tearDown(self):
        os.close(self.read_fd)
        if self.write_fd is not None: os.close(self.write_fd)

    def test_multiple_buffered_packets_are_consumed_independently(self):
        os.write(self.write_fd, b'{"a":1}\n{"b":2}\n')
        self.assertEqual(self.channel.read(1), {"a": 1})
        self.assertEqual(self.channel.read(1), {"b": 2})

    def test_utf8_can_be_split_across_writes_without_value_change(self):
        data = (encode({"name": "أَمَل ٠٠١٥"})+"\n").encode()
        def writer():
            for byte in data: os.write(self.write_fd, bytes([byte]))
        thread = threading.Thread(target=writer); thread.start()
        self.assertEqual(self.channel.read(1), {"name": "أَمَل ٠٠١٥"})
        thread.join()

    def test_partial_line_cannot_block_forever_after_first_readable_byte(self):
        os.write(self.write_fd, b'{')
        with self.assertRaisesRegex(HarnessError, "external_reply_timeout"):
            self.channel.read(0.03)

    def test_wire_rejects_non_utf8_json_bytes(self):
        for encoding in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
            with self.subTest(encoding=encoding):
                os.write(self.write_fd, '{"text":"نص"}'.encode(encoding) + b'\n')
                with self.assertRaisesRegex(HarnessError, "invalid_json"):
                    self.channel.read(1)

    def test_oversized_line_is_rejected_without_unbounded_read(self):
        self.channel.max_line_bytes = 5
        os.write(self.write_fd, b'{"too":"large"}\n')
        with self.assertRaisesRegex(HarnessError, "wire_packet_too_large"):
            self.channel.read(1)

    def test_closed_external_channel_is_not_fabricated_as_a_tool_response(self):
        os.close(self.write_fd); self.write_fd = None
        with self.assertRaisesRegex(HarnessError, "external_channel_closed"):
            self.channel.read(1)

    def test_user_reply_has_exact_correlation_and_no_extra_permission_fields(self):
        os.write(self.write_fd, b'{"kind":"user_response","call_id":"q1","text":"yes","approved":true}\n')
        with self.assertRaisesRegex(HarnessError, "mismatched_user_response"):
            self.channel.ask("Clarify?", "q1", 1)
        self.assertIn('"kind":"user_request"', self.out.getvalue())
