# Pure filters for the fleet inventory report.
#
# ansible/templates/fleet-inventory.md.j2 keeps the markdown layout; these
# filters own the parsing and classification that is hard to read — and hard to
# test — as Jinja. Each is a pure function of its inputs, so the report can be
# rendered byte-for-byte from the fixtures in sim/inventory-report/ and each
# transform can be unit-tested on its own in sim/test-inventory-report.py.
#
# They are loaded through `filter_plugins = ./filter_plugins` in ansible.cfg.


def classify_containers(containers):
    """Annotate parsed container rows with the resolved "Published" column.

    ``containers`` is the list of dicts produced by
    ``community.general.from_csv`` with the eight public fields the play
    extracts from container inspection (name, image, state, restart, project,
    network, ports, id).  The play never collects Config.Env; nothing here
    widens that.

    The returned rows are the same eight fields plus a ``published`` key
    holding the text the table shows in its Published column:

    * the published ports, when Docker maps any;
    * ``host net — see Listening`` for host networking;
    * ``net of `<name>``` for a namespace shared with another container,
      resolved from the peer's id to its stable name — falling back to the
      first twelve id characters when the peer is no longer in this host's
      list (a namespace can be shared with a container since removed, and
      saying so honestly beats a blank; ``service:<name>`` from Compose passes
      through the same way);
    * ``—`` when none of those apply.

    Ports and network are trimmed exactly as the template used to trim them.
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


def parse_btrfs(stdout_lines):
    """Parse ``audit_btrfs.stdout_lines`` into renderable filesystems.

    The read prints three kinds of line (see the play in
    ansible/playbooks/hosts/inventory.yml):

    * ``== mount <uuid> <mountpoint> <options>`` for every btrfs mount, whose
      ``subvolid=<id>`` option ties a subvolume to the mount point;
    * ``== filesystem <uuid> <mountpoint>`` once per filesystem, followed by
      its ``btrfs subvolume list -a`` lines
      (``ID <id> gen <gen> top level <top> path <FS_TREE>/<path>``);
    * ``== unreadable <mountpoint>`` where a filesystem could not be listed.

    Returns a dict::

        {
            'unreadable': [<mountpoint>, ...],     # in the order printed
            'filesystems': [{
                'uuid': <uuid>,
                'via': <mountpoint>,               # where it was listed through
                'top_level': [<mountpoint>, ...],  # subvolid=5 mounts
                'subvolumes': [{
                    'id': <id>,
                    'path': <path>,                # <FS_TREE>/ prefix removed
                    'mounted': [<mountpoint>, ...],
                }, ...],
            }, ...],
        }

    Mounts are keyed by filesystem uuid and subvolume id, so two filesystems'
    subvolume 256 stay apart, and the ``<FS_TREE>/`` prefix is dropped once so
    the committed file does not churn on it.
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

    # Attach mount points after the full pass, because a subvolume's mount may
    # be printed before or after the filesystem that lists it.
    for filesystem in filesystems:
        filesystem['top_level'] = mounted.get(filesystem['uuid'] + '/5', [])
        for subvolume in filesystem['subvolumes']:
            subvolume['mounted'] = mounted.get(
                filesystem['uuid'] + '/' + subvolume['id'], [])

    return {'unreadable': unreadable, 'filesystems': filesystems}


class FilterModule:
    def filters(self):
        return {
            'fleet_classify_containers': classify_containers,
            'fleet_parse_btrfs': parse_btrfs,
        }
