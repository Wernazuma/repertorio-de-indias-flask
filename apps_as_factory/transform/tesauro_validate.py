"""Validate data/tesauro.xml against data/tesauro.xsd plus the extra rules
(one target per link, heading depth <= 3, Spanish label, no self/cyclic
broader relations, known concept ids, source ids present in data/fuentes.csv).

    py -3.9 transform/tesauro_validate.py [path/to/tesauro.xml] [--quiet]

Exit code 1 on errors. Warnings (unresolved old links) do not fail.
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(APP, 'enciclopedia'))
import tesauro_xml as tx  # noqa: E402


def source_ids():
    path = os.path.join(APP, 'data', 'fuentes.csv')
    ids = set()
    with open(path, encoding='utf-8-sig') as f:
        for r in csv.DictReader(f, delimiter=';'):
            for k in ('fuenteID', 'FuenteID'):
                if (r.get(k) or '').strip():
                    ids.add(r[k].strip().lower())
    return ids


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    xml_path, xsd_path = tx.data_paths(APP)
    if args:
        xml_path = args[0]
    ids = source_ids()
    problems = tx.validate(xml_path, xsd_path, source_exists=lambda s: s.strip().lower() in ids)
    errors = [m for l, m in problems if l == 'error']
    warnings = [m for l, m in problems if l == 'warning']
    if '--quiet' not in sys.argv:
        for m in warnings:
            print('WARNING', m)
    for m in errors:
        print('ERROR  ', m)
    print('%s: %d errors, %d warnings' % (xml_path, len(errors), len(warnings)))
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
