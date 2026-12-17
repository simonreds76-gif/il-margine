"""Stage a collector Opera-path change; never edit source files or restart Opera."""
from pathlib import Path
import argparse
import re

NAMES = ('Run-Capture.ps1', 'Open-StatsHubSignIn.ps1', 'capture.js')

def once(text, regex, replacement):
    matches = list(re.finditer(regex, text, re.MULTILINE))
    if len(matches) != 1:
        raise ValueError('Expected precisely one matching anchor; no files staged')
    m = matches[0]
    return text[:m.start()] + replacement(m) + text[m.end():]

def patch(name, text):
    # Accept installation paths from different local usernames, not an arbitrary
    # base directory. The three launch paths must all change together.
    ps = r"'[A-Za-z]:\\Users\\[^\\'\r\n]+\\AppData\\Local\\Programs\\Opera"
    if name == NAMES[0]:
        text = once(text, r'^(\$root = \$PSScriptRoot)(\r?\n)',
            lambda m: m[1]+m[2]+"$pinnedOperaRoot = Join-Path $root 'browser-runtime'"+m[2])
        text = once(text, r"(?<=\[regex\]::Escape\()" + ps + r"\\'",
            lambda m: r"$pinnedOperaRoot+'\'")
        return once(text, r"(^[ \t]*\$operaRoot = )" + ps + r"'(?=\r?$)",
            lambda m: m[1]+"$pinnedOperaRoot")
    if name == NAMES[1]:
        return once(text, r"(^\$operaRoot=)" + ps + r"'(?=\r?$)",
            lambda m: m[1]+"Join-Path $PSScriptRoot 'browser-runtime'")
    if name == NAMES[2]:
        return once(text, r"(^[ \t]*const root=)'[A-Za-z]:\\\\Users\\\\[^\\'\r\n]+\\\\AppData\\\\Local\\\\Programs\\\\Opera'(?=;\r?$)",
            lambda m: m[1]+"path.join(__dirname,'browser-runtime')")
    raise ValueError('Unexpected collector script')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('collector', type=Path)
    parser.add_argument('scratch', type=Path, help='New, empty staging directory outside the collector')
    args = parser.parse_args()
    root, out = args.collector.resolve(), args.scratch.resolve()
    if root == out or root in out.parents or out.exists():
        parser.error('Use a new staging directory outside the collector')
    results = {name:patch(name,(root/name).read_bytes().decode('utf-8')) for name in NAMES}
    out.mkdir()
    for name, text in results.items():
        (out/name).write_bytes(text.encode('utf-8'))
    print('Three collector scripts staged only. No running state changed.')

if __name__ == '__main__':
    main()
