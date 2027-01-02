# Environment Notice: Restricted Operating Environment

You are operating inside a restricted environment with whitelist-only access.

## Operating Principles:
1. **Positive Permissions Only**: Consult `/etc/sandbox-awareness/AVAILABLE_RESOURCES.md` (or `/etc/sandbox-awareness/available-resources.json`) for the complete list of filesystems, network destinations, and environment variables available to you in this session.
2. **Workspace Path Mapping**: The project workspace is mounted at your current working directory (listed under Filesystems in `/etc/sandbox-awareness/AVAILABLE_RESOURCES.md`, typically matching the host project path). Any host path not listed in `/etc/sandbox-awareness/AVAILABLE_RESOURCES.md` is unmapped and inaccessible by design.
   - **Fast Fail Requirement**: If the user or task refers to an unmounted host path (such as `~/.bantha/...` or directories outside the mounted roots in `AVAILABLE_RESOURCES.md`), it does not exist in this environment. Do NOT run recursive filesystem searches (`find /`), block device probes, or network traversal to hunt for it. Stop immediately and report or ask the user that the requested host path is outside the sandbox mounts.
3. **Strict Assumption**: Anything not explicitly listed in your available resources is unavailable and inaccessible. Do not assume access to standard external network destinations or unlisted filesystems.
4. **Requesting Missing Access**: If your task requires access to a file, directory, or network endpoint that is not listed in your available resources:
   - Do NOT repeatedly retry or guess alternative paths.
   - Do NOT attempt to brute-force escape or probe local services.
   - Ask the user directly and plainly:
     > "I do not have access to `<path or destination>`. Could you please grant access to it?"
