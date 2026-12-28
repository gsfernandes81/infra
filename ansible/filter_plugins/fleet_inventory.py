# Pure filters for the fleet inventory report. Loaded through
# `filter_plugins = ./filter_plugins` in ansible.cfg; the template keeps the
# markdown layout, these own the parsing and classification.


def fleet_classify_containers(containers):
    """Annotate container rows with the resolved "Published" column.

    ``containers`` is the list from ``community.general.from_csv`` with the
    eight public inspection fields (name, image, state, restart, project,
    network, ports, id); the play never collects Config.Env. Returns the same
    rows plus a ``published`` key: the published ports, ``host net — see
    Listening``, ``net of `<name>``` (peer id resolved to name, falling back to
    its first twelve characters), or ``—``.
    """
    id_to_name = {c.get('id'): c.get('name') for c in containers}
    annotated = []
    for container in containers:
        network = (container.get('network') or '').strip()
        ports = (container.get('ports') or '').strip()
        peer = network.split(':', 1)[1] if ':' in network else ''
        if ports:
            published = ports
        elif network == 'host':
            published = 'host net — see Listening'
        elif peer:
            published = 'net of `' + id_to_name.get(peer, peer[:12]) + '`'
        else:
            published = '—'
        row = dict(container)
        row['published'] = published
        annotated.append(row)
    return annotated


def fleet_parse_btrfs(stdout_lines):
    """Parse ``audit_btrfs.stdout_lines`` into renderable filesystems.

    Returns ``{'unreadable': [...], 'filesystems': [...]}``. Each filesystem
    has ``uuid``, ``via``, ``top_level`` (subvolid=5 mounts) and ``subvolumes``
    (``id``, ``path``, ``mounted``). Mounts are keyed by filesystem uuid and
    subvolume id so two filesystems' subvolume 256 stay apart, and the
    ``<FS_TREE>/`` path prefix is dropped once.
    """
    mounted = {}
    filesystems = []
    unreadable = []
    current = None
    for line in stdout_lines:
        if line.startswith('== mount '):
            parts = line.split(' ')
            options = parts[4] if len(parts) > 4 else ''
            for option in options.split(','):
                if option.startswith('subvolid='):
                    key = parts[2] + '/' + option[9:]
                    mounted[key] = mounted.get(key, []) + [parts[3]]
        elif line.startswith('== filesystem '):
            parts = line.split(' ')
            current = {
                'uuid': parts[2],
                'via': parts[3] if len(parts) > 3 else '',
                'subvolumes': [],
            }
            filesystems.append(current)
        elif line.startswith('== unreadable '):
            unreadable.append(line[14:])
        elif current is not None and line.startswith('ID ') and ' path ' in line:
            current['subvolumes'].append({
                'id': line.split(' ')[1],
                'path': line.split(' path ', 1)[1].replace('<FS_TREE>/', '', 1),
            })

    for filesystem in filesystems:
        filesystem['top_level'] = mounted.get(filesystem['uuid'] + '/5', [])
        for subvolume in filesystem['subvolumes']:
            subvolume['mounted'] = mounted.get(
                filesystem['uuid'] + '/' + subvolume['id'], [])

    return {'unreadable': unreadable, 'filesystems': filesystems}


class FilterModule:
    def filters(self):
        return {
            'fleet_classify_containers': fleet_classify_containers,
            'fleet_parse_btrfs': fleet_parse_btrfs,
        }
