import glob
import os
import re

from django.test import SimpleTestCase

from webodm import settings


class TestPluginScripts(SimpleTestCase):
    def test_stylesheets_are_loaded_without_query(self):
        """
        SystemJS only recognizes stylesheets by the end of their address. With
        something after .css it runs them as scripts and the plugin does not load.
        """
        scripts = glob.glob(os.path.join(settings.BASE_DIR, "coreplugins", "*", "public", "*.js"))
        self.assertTrue(len(scripts) > 0)
        for script in scripts:
            with open(script, encoding="utf-8") as f:
                self.assertIsNone(re.search(r"build/[\w-]+\.css\?", f.read()), script)
