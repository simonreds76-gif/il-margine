import unittest
from statshub_stage_opera_pin import patch

P = "'C:\\Users\\example\\AppData\\Local\\Programs\\Opera'"
JS = r"'C:\\Users\\example\\AppData\\Local\\Programs\\Opera'"

class PinTests(unittest.TestCase):
    def test_launcher_uses_same_pin_for_launch_and_process_check(self):
        src = "$root = $PSScriptRoot\r\n$exePattern='^'+[regex]::Escape("+P[:-1]+"\\')+'tail'\r\n$operaRoot = "+P+"\r\n"
        result = patch('Run-Capture.ps1',src)
        self.assertIn("[regex]::Escape($pinnedOperaRoot+'\\')", result)
        self.assertIn("$operaRoot = $pinnedOperaRoot", result)
        self.assertIn("Join-Path $root 'browser-runtime'", result)
        self.assertEqual(result.count('\n'), result.count('\r\n'))
        self.assertNotIn("Programs\\Opera", result)

    def test_signin_uses_pin(self):
        result = patch('Open-StatsHubSignIn.ps1',"$operaRoot="+P+"\n")
        self.assertEqual(result,"$operaRoot=Join-Path $PSScriptRoot 'browser-runtime'\n")

    def test_node_uses_pin(self):
        result = patch('capture.js',"const root="+JS+";\n")
        self.assertEqual(result,"const root=path.join(__dirname,'browser-runtime');\n")

    def test_drift_is_rejected(self):
        with self.assertRaises(ValueError):
            patch('Run-Capture.ps1',"$root = $PSScriptRoot\n")
        with self.assertRaises(ValueError):
            patch('capture.js',"const root="+JS+";\nconst root="+JS+";\n")

if __name__ == '__main__':
    unittest.main()
