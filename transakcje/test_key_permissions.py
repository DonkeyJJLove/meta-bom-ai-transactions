"""Check the actual permissions on a newly protected test key."""
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest

from .key_permissions import protect_private_key


class KeyPermissionTests(unittest.TestCase):
    def test_new_private_key(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.key"
            with path.open("xb") as stream:
                protect_private_key(stream.fileno(), path)
                stream.write(b"synthetic test content")
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                return
            script = """
                $ErrorActionPreference='Stop'
                $acl=Get-Acl -LiteralPath $env:MB_KEY_PERMISSION_TEST
                $expected=@('S-1-3-4','S-1-5-18','S-1-5-32-544')
                $rules=@($acl.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier]))
                $actual=@($rules | ForEach-Object {$_.IdentityReference.Value} | Sort-Object -Unique)
                $bad=@($rules | Where-Object {
                    $_.IsInherited -or $_.AccessControlType -ne 'Allow' -or
                    ($expected -notcontains $_.IdentityReference.Value) -or
                    ($_.FileSystemRights -band [System.Security.AccessControl.FileSystemRights]::FullControl) -ne
                        [System.Security.AccessControl.FileSystemRights]::FullControl
                })
                if((-not $acl.AreAccessRulesProtected) -or $rules.Count -ne 3 -or
                   $actual.Count -ne 3 -or $bad.Count){exit 1}
            """
            powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                           env={**os.environ,"MB_KEY_PERMISSION_TEST":str(path)}, check=True)
