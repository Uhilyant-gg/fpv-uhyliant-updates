import unittest

from source_text import startup_text


class Tests(unittest.TestCase):
    def test_main_does_not_enable_destructive_transport_at_startup(self):
        text = startup_text()
        self.assertNotIn('AuthenticatedCameraTransport(', text)
        self.assertNotIn('ExistingSshTransport(', text)
        self.assertNotIn('configure_transport(', text)


if __name__ == '__main__':
    unittest.main()
