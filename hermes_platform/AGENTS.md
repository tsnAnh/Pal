# hermes_platform/ — machine facts and resource lookup

Distinguish the control host (where this Python runs) from the terminal execution target
(SSH/container) and the Desktop client (another machine): `host.*` answers only the first.
Resolvers land in `hermes_platform/resolver/`. Lookup never installs, downloads, or starts anything.
