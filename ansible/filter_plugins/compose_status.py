"""Verify names and health without echoing raw Compose output."""
from collections import defaultdict


def compose_status_errors(lines, expected, module_names, oneshots, before, after):
    rows = defaultdict(list)
    for line in lines:
        name, _, status = line.partition(' ')
        rows[name].append(status)
    errors = []
    for name in sorted(set(expected) | set(module_names) | set(oneshots) | set(rows)):
        if len(rows[name]) != 1:
            errors.append(name + ' missing or duplicate status')
        elif name in oneshots:
            if rows[name][0].split()[:2] != ['Exited', '(0)']:
                errors.append(name + ' did not exit successfully')
        elif '(paused)' in rows[name][0].lower():
            errors.append(name + ' is paused')
        elif not rows[name][0].startswith('Up ') or 'unhealthy' in rows[name][0]:
            errors.append(name + ' not running or unhealthy')
    for index, name in enumerate(oneshots):
        finished = after[index].get('stdout', '').strip()
        if (after[index].get('rc') != 0 or not finished
                or finished == before[index].get('stdout', '').strip()):
            errors.append(name + ' did not run in this up')
    return errors


class FilterModule:
    def filters(self):
        return {'compose_status_errors': compose_status_errors}
