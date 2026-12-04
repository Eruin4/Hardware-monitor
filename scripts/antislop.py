#!/usr/bin/env python3
"""Offline, conservative C/Bash anti-slop checks. Diagnostics never quote source."""
import argparse
import bisect
import fnmatch
import json
from pathlib import Path
import re
import sys


CONFIG = Path(__file__).with_name('antislop-rules.json')


def blank(text):
    return ''.join('\n' if c == '\n' else ' ' for c in text)


def views(text, language):
    """Preserve offsets while separating comments, literals and executable text."""
    code = list(text)
    literals = list(text)
    comments = []
    if language == 'c':
        token = re.compile(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\[\s\S]|[^"\\])*"|\'(?:\\[\s\S]|[^\'\\])*\'')
        for match in token.finditer(text):
            start, end = match.span()
            code[start:end] = blank(match.group())
            if match.group().startswith(('//', '/*')):
                literals[start:end] = blank(match.group())
                comments.append((start, match.group()))
    else:
        # Here-documents are data. Delimiters are gathered outside quoted strings.
        quote = None
        heredocs = []
        active = None
        offset = 0
        for line in text.splitlines(keepends=True):
            if active:
                code[offset:offset + len(line)] = blank(line)
                literals[offset:offset + len(line)] = blank(line)
                delimiter, strip_tabs = active
                candidate = line.lstrip('\t') if strip_tabs else line
                if candidate.rstrip('\r\n') == delimiter:
                    active = heredocs.pop(0) if heredocs else None
                offset += len(line)
                continue
            i = 0
            while i < len(line):
                c = line[i]
                pos = offset + i
                if c == '\\' and quote != "'":
                    code[pos:pos + 2] = blank(line[i:i + 2])
                    i += 2
                    continue
                if quote:
                    code[pos] = '\n' if c == '\n' else ' '
                    if c == quote:
                        quote = None
                elif c in "\"'":
                    quote = c
                    code[pos] = ' '
                elif c == '#' and (i == 0 or line[i - 1].isspace() or line[i - 1] in ';|&()'):
                    if not (offset == 0 and line.startswith('#!')):
                        comments.append((pos, line[i:].rstrip('\r\n')))
                    code[pos:offset + len(line)] = blank(line[i:])
                    literals[pos:offset + len(line)] = blank(line[i:])
                    break
                elif line.startswith('<<', i) and not line.startswith('<<<', i):
                    match = re.match(r'<<(-?)\s*([\'\"]?)([\w-]+)\2', line[i:])
                    if match:
                        heredocs.append((match[3], bool(match[1])))
                i += 1
            if quote is None and heredocs:
                active = heredocs.pop(0)
            offset += len(line)
    return ''.join(code), ''.join(literals), comments


def excluded(path, patterns):
    return any(fnmatch.fnmatchcase(path, p) for p in patterns)


def scan_file(path, relative, config):
    language = config['extensions'].get(path.suffix)
    if language is None:
        return []
    text = path.read_text(encoding='utf-8')
    code, literals, comments = views(text, language)
    starts = [0] + [m.end() for m in re.finditer('\n', text)]
    ignored = set()
    for start, comment in comments:
        if re.search(config['ignore_pattern'], comment):
            first = bisect.bisect_right(starts, start)
            last = bisect.bisect_right(starts, start + len(comment) - 1)
            ignored.update(range(first, last + 1))
            # Standalone markers also cover the following source line.
            if not text[starts[first - 1]:start].strip():
                ignored.add(last + 1)
    findings = {}
    for rule in config['rules']:
        if language not in rule.get('languages', ['c', 'shell']):
            continue
        if excluded(relative, rule.get('exclude', [])):
            continue
        scope = rule['scope']
        if scope == 'comment':
            regions = [(s, c) for s, c in comments
                       if not re.search(config['license_pattern'], c)]
        elif scope == 'code':
            regions = [(0, code)]
        elif scope == 'literal-code':
            regions = [(0, literals)]
        else:
            regions = [(0, text)]
        for base, region in regions:
            for pattern in rule['patterns']:
                expression = pattern['regex'] if isinstance(pattern, dict) else pattern
                for match in re.finditer(expression, region, re.MULTILINE | re.IGNORECASE):
                    position = base + match.start()
                    # Leading indentation/newlines must not move a diagnostic off its code.
                    position += len(match.group()) - len(match.group().lstrip())
                    line = bisect.bisect_right(starts, position)
                    end_line = bisect.bisect_right(starts, base + match.end() - 1)
                    if any(n in ignored for n in range(line, end_line + 1)):
                        continue
                    finding = {'file': relative, 'line': line, 'rule': rule['id'],
                               'severity': rule.get('severity', 'warning'),
                               'message': rule['message']}
                    if isinstance(pattern, dict):
                        finding['kind'] = pattern['kind']
                        finding['message'] = pattern['kind']
                    # No matching text, groups, or source snippets enter diagnostics.
                    findings[(line, rule['id'])] = finding
    return list(findings.values())


def scan(path, config):
    if not path.exists() or path.is_symlink():
        raise ValueError('scan path must exist and must not be a symlink')
    root = path if path.is_dir() else path.parent
    paths = sorted(path.rglob('*')) if path.is_dir() else [path]
    findings = []
    for candidate in paths:
        relative = candidate.relative_to(root).as_posix()
        if candidate.is_symlink() or any(part in config['exclude_directories'] for part in candidate.relative_to(root).parts):
            continue
        if not candidate.is_file() or excluded(relative, config['exclude']):
            continue
        findings.extend(scan_file(candidate, relative, config))
    return sorted(findings, key=lambda f: (f['file'], f['line'], f['rule']))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path)
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('--json', action='store_true', help='emit a JSON array')
    args = parser.parse_args(argv)
    try:
        config = json.loads(args.config.read_text(encoding='utf-8'))
        findings = scan(args.path, config)
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, re.error):
        # Even invalid input/config errors must not echo potentially sensitive source.
        print('antislop: unable to read input or apply configuration', file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(findings, indent=2))
    else:
        for finding in findings:
            print('{file}:{line}:{rule}:{message}'.format(**finding))
    return int(any(f['severity'] == 'error' for f in findings))


if __name__ == '__main__':
    sys.exit(main())
