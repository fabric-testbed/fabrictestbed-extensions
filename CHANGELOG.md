# Change Log

This is the changelog file for FABRIC testbed extensions.  All notable
changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

### Changed
- Raise the `fabrictestbed` dependency from 2.1.1 to 2.1.2. It adds `fabrictestbed.external_api.client_headers.orchestrator_token()`, which runs the Orchestrator calls in a block under another token, and `create_agent_token()` on the Credential Manager client and `FabricManagerV2`, which mints a Credential Manager agent token limited to named slices. Together they let an application such as LoomAI run an agent's FABRIC calls under a token the Orchestrator limits ([fabrictestbed#116](https://github.com/fabric-testbed/fabrictestbed/pull/116), [#118](https://github.com/fabric-testbed/fabrictestbed/pull/118))
- Raise the `fabrictestbed` dependency from 2.1.0 to 2.1.1. Requests to the Orchestrator and the Credential Manager now send `User-Agent: fabrictestbed/<version>` (previously `python-requests/<version>`), and an application built on fablib, such as LoomAI, can add its own headers with `fabrictestbed.external_api.client_headers.set_client_headers()` or, for one block of work, `client_headers()`. The Orchestrator uses them to count requests by client and by actor (user or agent) ([fabrictestbed#114](https://github.com/fabric-testbed/fabrictestbed/pull/114))

### Fixed
- Fix the first FABRIC call hanging when no bastion username is configured, such as on a fresh setup. Since 2.1.0 the bastion-username check is deferred to the first build of the manager, which looks the username up from the Core API (`determine_bastion_username` → `get_user_info` → `get_manager`). The manager was marked built only after the build returned, so that lookup started another build, which did the same, without end, each step making network calls. `get_manager()` now marks the manager built before building it, so the lookup uses the manager being built, and clears the mark if the build fails so the next call tries again

## 2.1.0

### Changed
- Raise the `fabrictestbed` dependency from 2.0.12 to 2.1.0, which brings `fabric-orchestrator-client` 2.1.0 and `fabric-fim` 2.1.0, the versions used by the 2.1 FABRIC control framework. FIM 2.1.0 keeps node ids and an unset gateway when a sliver is written as JSON, and reads empty slivers and empty containers back from JSON; nothing else changes from 2.0.1

## 2.0.10

### Fixed
- Fix first-time setup on FABRIC JupyterHub leaving fablib on a token file nothing renews. Since 2.0.3, `FablibManager(project_id=...)`, the first cell of `configure_and_validate.ipynb`, failed on a fresh setup with "Missing required configuration: bastion_username": the manager became lazy, so the bastion username was no longer looked up from the Core API before the configuration check. It is again looked up when the manager is first built, and only an offline `FablibManager` still requires it up front. The error suggested `fabric-cli configure setup`, which ignored `$FABRIC_TOKEN_LOCATION` (the token file JupyterHub renews at every server start), wrote a new token to `~/work/fabric_config/id_token.json` and pointed `fabric_rc` at it. Once that token's refresh token stopped working, every token refresh failed until `fabric_rc` was edited by hand. Without `--config-dir`, `configure setup` now uses `$FABRIC_TOKEN_LOCATION` when it is set (refreshing it, or creating a new token in that file if the refresh token is invalid) and warns when an existing `fabric_rc` points elsewhere. On JupyterHub, configuration errors now point to the `configure_and_validate` notebook, and a missing token file to restarting the server. The same 2.0.3 change broke `FablibManager(id_token=...)` without a project ID (as used by servers that receive each user's token, such as the FABRIC MCP server): it failed with "Missing required configuration: project_id", although the project is read from the token when the manager is built. With an `id_token`, the project ID is again taken from the token then, and building the manager raises `ConfigException` if the token has none (PR [#539](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/539))
- Fix the bandwidth of an L2 network being dropped when `NetworkService.set_bandwidth()` is called before the network's second interface is attached. Attaching the second interface turns the network into a site-to-site service (e.g. L2Bridge to L2STS), which rebuilt the service without its bandwidth, and the new interface kept its default bandwidth instead of the requested one. The requested bandwidth is now carried over and applied to interfaces attached later
- Fix `Slice.renew(end_date=...)` renewing to the wrong end time. The end date was turned into whole days from now, rounded down, and the slice renewed for that many days: an end date built as "now + N days" renewed for N - 1 days, and the time of day was dropped. An end date less than a day away gave a lease of 0 hours, which `submit()` treats as no renewal, so nothing was sent to the orchestrator and no error was raised; an end date in the past was sent anyway. The end date is now sent to the orchestrator as given. An end date that is malformed or not in the future, and `days` below 1, raise `ValidationError` (PR [#536](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/536))
- Fix `list_sites()` and the site filters reporting no P4 switch at any site. The orchestrator's resources summary lists a site's P4 switches under `p4_switches` rather than as a component, and the V2 site conversion never read it, so `p4-switch_capacity` and `p4-switch_available` were always 0 and `get_random_sites(filter_function=lambda x: x['p4-switch_available'] > 0)` found nothing. The switches of a site are now added up from that list (PR [#535](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/535))
- Fix every FABRIC token being rejected once the Credential Manager publishes a post-quantum signing key. The Credential Manager can now list an ML-DSA key (`kty: AKP`) after its RSA key in `/certs`, and later sign tokens with it ([CredentialManager#128](https://github.com/fabric-testbed/CredentialManager/pull/128)). `fabric_fss_utils` before 1.8.0 parsed every listed key as RSA, so token validation failed for all tokens, RS256 ones included, as soon as the second key appeared. The `fabrictestbed` dependency is raised from 2.0.10 to 2.0.11 and `fabric_fss_utils` from 1.7.0 to 1.8.0, which validate tokens signed with either key; `fabrictestbed` 2.0.11 also requires `cryptography` 48 or later. A token signed with ML-DSA-65 is about 4 KB larger than an RS256 one ([fabrictestbed#111](https://github.com/fabric-testbed/fabrictestbed/pull/111), PR [#534](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/534))
- Fix users being logged out by a failed token refresh. The Credential Manager exchanges the single-use refresh token before it issues the FABRIC token, so a refresh that then fails (for example because the configured project is no longer active) used up the token, and the client retried the request with the spent one. `fabrictestbed` 2.0.10 keeps the replacement token the Credential Manager returns in that case, sends a token refresh at most once and does not follow redirects for it. The dependency is raised from 2.0.8 to 2.0.10, which also brings in the 2.0.9 quota usage fix ([fabrictestbed#109](https://github.com/fabric-testbed/fabrictestbed/pull/109), PR [#533](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/533))
- Fix dataplane interfaces left DOWN with no IP when NetworkManager is installed but does not manage the NICs. This is the case on Ubuntu after `apt install cuda`, which pulls in `network-manager` next to netplan/networkd. fablib picked the nmcli backend because `nmcli` existed, `nmcli c up` failed with "No suitable device", and the failure was ignored, so neither netplan nor `ip` was tried. The backend is now chosen per device (nmcli only when NetworkManager manages it, otherwise netplan, otherwise `ip`). nmcli/netplan commands now check their exit status, and the address is verified after configuration, falling back nmcli → netplan → `ip`. Rocky and stock Ubuntu are unchanged (PR [#524](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/524))
- Fix `post_boot_config` printing "CephFS storage configured" when the mount script failed. `_setup_ceph_on_node` now raises on a non-zero exit, so the failure is reported (PR [#524](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/524))
- Fix CephFS mounts set up by `Slice.post_boot_config()` disappearing after a VM reboot. The generated `mount_<user>.sh` ran a one-shot `mount -t ceph` and never wrote `/etc/fstab`, so after a reboot jobs silently wrote to the VM's local disk under `/mnt/cephfs` instead of Ceph. The script now adds an fstab entry for each mounted path (`mds_namespace=` so kernel 5.4 accepts it, `_netdev,nofail` so boot never blocks on an unreachable cluster), skips mount points that already have one, keeps a one-time `/etc/fstab.fablib.bak` backup, and can be disabled with `CEPH_PERSIST=0` (PR [#523](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/523))
- Fix `Slice.submit()` / `Slice.modify()` with `wait=True` returning the pre-modify topology with no error. `modify_slice()` returns as soon as the request is accepted, but the slice state only leaves `StableOK` a few seconds later, and `wait()` / `wait_jupyter()` treat `StableOK` as done. The state is now sampled before the request is sent, and the wait first waits for it to change (Issue [#519](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/519))
- Fix `Slice.submit()` / `Slice.modify()` with `wait=True` failing after 30 minutes with "Timeout exceeded ... waiting for the modify request ... to be picked up by the orchestrator; state never left StableOK" on modifies that change only user data, such as saving `fablib_data` from LoomAI, or nothing at all. The orchestrator does not change the slice state for these modifies, so the modify-start wait above could never finish. When the orchestrator returns no reservations and the submitted topology keeps every live sliver, the wait now gives up after a short grace period and continues. Modifies that add, change or remove slivers are still waited on in full (PR [#526](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/526))
- Fix stale network addressing after a topology refresh: `get_network_services(force_refresh=True)` now calls `NetworkService.update()` instead of only reassigning `fim_network_service`, so cached subnet, gateway and reservation state no longer survive the refresh (Issue [#519](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/519))
- Fix `NodeValidator` type annotations in `fablib/validator.py` using `Optional`, `Tuple` and `Dict` without importing them, which made `typing.get_type_hints()` and the Sphinx typehints extension fail with `NameError` (PR [#520](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/520))
- Fix the documentation build: `sphinx-build -W` failed with over 200 warnings on `main`. The slice, site and interface pages documented each class twice, the resources page pointed at the removed `fablib.resources` module, nine modules used `Optional`/`Tuple`/`Dict` in annotations without importing them, and the `generate_ceph_bundle()` docstring had broken reST (PR [#520](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/520))
- Fix FabNetv4Ext public IP takeovers. The FabNetv4Ext subnet is shared by every slice at a site, and the AM silently replaces a requested public IP that another slice already holds. A user who then configured the *requested* address (or one from `get_available_ips()`) took over the other slice's IP, breaking both. fablib now refuses to configure an address that was not granted: `node.ip_addr_add()` / `interface.ip_addr_add()` and `interface.set_ip_addr()` raise `ValidationError`, `auto`-mode interfaces only get granted public IPs, and `post_boot_config()` skips a stored address that was not granted (PR [#522](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/522))
- Fix `auto`-mode interfaces storing the string `"None"` as their address when no IP could be allocated (PR [#522](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/522))
- `slice.submit()` / `slice.modify()` now warn when the AM granted different public IPs than were requested (PR [#522](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/522))
- Fix post-boot configuration failing with `'NoneType' object has no attribute 'get_gateway'` on slices that add a route through a network before it is provisioned, which includes every `node.enable_storage()` / `node.add_fabnet()` slice and CREASE analyzers and monitors. `NetworkService.get_gateway()` / `get_subnet()` again return the `"<name>.gateway"` / `"<name>.subnet"` placeholders for an unprovisioned network: `add_route()` stores them and `Node.config()` resolves them to the real addresses after provisioning. Returning `None` instead (Issue [#519](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/519)) stored the route's next hop as the string `"None"` (PR [#525](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/525))
- Numerous fixes to Crinkle systems:
    - Fix `CrinkleMonitor.MonitorData`'s shared mutable default `iface_mappings`, which leaked interface mappings between monitors
    - Fix post-boot failing on Crinkle slices with monitors at more than one site
    - Raise `CrinkleMonitor.default_disk` from 10 to 100 GB, as the monitor image does not fit in 10 GB
    - Fix the monitor's core-count check underflowing when given fewer lcores than ports
    - Fix Crinkle monitors losing PTP synchronisation at the post-boot reboot. Automatic upgrades are paused during setup, and `setup_ptp()` upgrades the kernel and installs its `linux-modules-extra` (`ptp_kvm`)
    - Fix `start_all_monitors(wait=True)` hanging. It now re-raises the first launch failure
    - Fix a race in `spade_reader.py` that left provenance edges referencing a flow Artifact never emitted, at about twice the SPADE ingest work per packet
    - Raise the edge limit of time-filtered provenance queries from 1,000 to 10,000,000 (`SPADE_TIME_EDGE_LIMIT`), which silently truncated results

### Added
- Add backbone link capacity planning for L2PTP bandwidth reservations. `fablib.find_paths(source, end, bandwidth=...)` lists backbone paths that can carry the requested bandwidth, with each path's `route_hops` (ready for `set_l2_route_hops()`), per-hop usable bandwidth and bottleneck. A reservation rides one physical link on every hop, so parallel links between two sites are not added together; a path that does not fit on known capacity but might on a link of unknown capacity (including a parallel link) is listed separately rather than dropped. Link capacity comes from the advertised FIM topology, following the FIM convention: a link's `capacities` is its total capacity and `capacity_allocations` what existing reservations hold; each interface's `capacities` is its port speed. `list_links()` gains `allocated_bandwidth`, `port_speed` and `usable_bandwidth` columns, where usable is capacity minus allocations, or unknown when capacity is not advertised or a port is slower than the capacity. The resources summary's `available_bandwidth` does not subtract existing reservations, so it is not used for planning. `ResourcesV2.get_path_bottleneck()` and the `fablib.link_capacity` module expose the same logic
- `NetworkService.set_bandwidth()` and `set_l2_route_hops()` now warn before submit when a hop of the requested route has less usable bandwidth than requested and no link of unknown capacity that might carry it
- Add docstrings for the 79 public modules, packages, classes and methods that had none, and describe the 121 `:param` fields that were left blank (PR [#520](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/520))
- Add Sphinx API reference pages for `attestable_switch`, `resources_v2`, `validator`, `config`, `constants`, `exceptions`, `ceph_s3_utils` and `ceph_fs_utils` (PR [#520](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/520))
- Document the modify-start wait in `Slice.submit()` / `Slice.modify()`, and add a slice modify flow to `docs/claude/SPEC.md` (PR [#520](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/520))
- Add `NetworkService.check_public_ip()`, `get_requested_public_ips()` and `get_public_ip_changes()`, and a `count=` argument to `make_ip_publicly_routable()` so fablib picks the candidate addresses (keeping any already granted) (PR [#522](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/522))
- Add zlib+base64 compression of per-element `user_data` that would exceed FIM's 2048-byte `UserData` limit. By default only those payloads are compressed, as fablib releases without compression cannot read a compressed payload. `FABRIC_COMPRESS_USER_DATA=always` compresses every payload above 256 bytes, and `0` turns compression off. A key that an older fablib writes beside a compressed payload is merged into the compressed value. `user_data` JSON is written without whitespace, so the stored strings of existing elements change on their next save
- Add `FABRIC_SSH_CONNECT_LIMIT` env var / `FablibManager(ssh_connect_limit=...)` to cap concurrent bastion SSH handshakes (default 8). Each connection step (bastion and node handshakes, tunnel channel open) times out after 60 seconds
- Add `CrinkleSlice.save_fablib_data()`, which keeps a local copy of the Crinkle data when the orchestrator rejects the save (e.g. HTTP 413) and reapplies it on reload
- Add the node name, duration and the first 120 characters of the command to the DEBUG log line of each `Node.execute()` command
- Add `CrinkleSlice.check_clock_sync()`, which checks each node's PTP synchronisation after the monitor reboot, repairs a failing node once, and records the result in `clock_status`
- Add Crinkle L3 monitored links. `CrinkleSlice.add_monitored_l3network()` builds one end, and `setup_l3_tunnels()` joins the two ends by VXLAN over FABNet. Ends in two slices are joined with `get_l3_tunnel_endpoints()` and `setup_l3_tunnels(peers=...)`.
- Add `CrinkleSlice.get_monitored_l3networks()` to list a slice's L3 link ends
- Add `CrinkleSlice.record_replay()`, `run_replay()`, `clear_replay()` and `get_monitor_log()` to record and replay monitor traffic from fablib. Commands are sent from the analyzer as raw IPv6 (`crease_command.py`), and the methods raise instead of sending a command the monitors would ignore. They need monitors set up with this release (monitor v0.7.3)
- Add a `replay_bursts` parameter to `CrinkleSlice.new_slice()` to size the monitor replay buffers, at about 0.3 MB of hugepage memory per burst and data port
- Add `CrinkleSlice` provenance queries `missing_frames`, `reordered_frames`, `delay_gt`, `path_of` and `state_when`, each as `dump_` (dict) and `list_` (table) methods

### Changed
- The `publish` workflow builds the PyPI release with Python 3.11 instead of 3.9. `ubuntu-latest` (now Ubuntu 26.04) no longer provides Python 3.9, so publishing failed before the package was built; the package requires Python 3.11 or later (PR [#540](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/540))
- Raise the `fabrictestbed` dependency from 2.0.11 to 2.0.12, which brings `fabric-orchestrator-client` 2.0.1 and `fabric-fim` 2.0.1. FIM 2.0.1 matches equality-only node lookups with plain dictionary reads instead of evaluating the query, several times faster on large topologies, with the same results (PR [#538](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/538))
- `NetworkService.make_ip_publicly_routable()` now validates its input: it raises `ValidationError` on a network that is not FabNetv4Ext/FabNetv6Ext, for the wrong address family, or for an address outside the subnet (or the gateway, network or broadcast address). It accepts a single address as well as a list, and returns the requested addresses (PR [#522](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/522))
- `NetworkService.get_public_ips()` returns `None` (with a warning) while a `make_ip_publicly_routable()` request has not been submitted, instead of returning the request as if it were granted (PR [#522](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/522))
- `Interface._config_nmcli` now issues a single chained SSH command per interface instead of 6-8 round trips
- `Attestable_Switch.switch_config()` brings its ports up in one SSH call instead of two per port
- Speed up Crinkle `post_boot_config` on large slices: batched and parallel node setup, one pass to resolve interface networks, and a single fablib data save
- Raise `CrinkleMonitor.default_cores` from 2 to 4, as 2-core monitors exit at startup
- `start_monitor()` launches the monitor detached and raises if it exits within 5 s. `start_monitor(wait=False)` now returns once the monitor is launched, not when it exits
- Crinkle downloads the monitor binary by version (`MONITOR_VERSION`), so each fablib release runs its own monitor build
- `spade_reader.py` writes provenance epochs to the nanosecond
- `dump_provenance()` no longer returns its internal `artifact` key

### Removed
- Remove `macos-14` from the unit test matrix. GitHub no longer provides that runner ("The configuration 'macos-14-arm64-us-default' is not supported"), so those jobs failed before starting; `macos-15` still covers macOS on ARM (PR [#533](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/533))
- **Breaking:** remove the unused `fabrictestbed_extensions.editors` package (`AbcTopologyEditor`, `CytoscapeTopologyEditor`, `GeoTopologyEditor`) and the `fabrictestbed_extensions.images` assets it used. Nothing in the package, its tests or the FABRIC jupyter-examples used them, and `AbcTopologyEditor` called an undefined function (PR [#521](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/521))
- **Breaking:** remove the unused `fabrictestbed_extensions.utils.node` (`NodeUtils`), `utils.slice` (`SliceUtils`) and `utils.abc_utils` (`AbcUtils`) modules. They predate fablib, nothing imports them, and they referenced undefined names that would have raised `NameError` (PR [#521](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/521))
- Remove the `ipycytoscape` and `ipyleaflet` dependencies, which only the topology editors used (PR [#521](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/521))
- Remove the legacy `tests/integration/abc_test.py` and `component_tests.py`, the `tests/benchmarks` suite and the `benchmarks` tox environment. None of them could run: `component_tests.py` failed to import, `abc_test.py` used `AbcUtils` without importing it, and the benchmark files did not match pytest's `test_*.py` pattern, so `tox -e benchmarks` collected no tests (PR [#521](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/521))

### Security
- Restrict the default `GITHUB_TOKEN` to `contents: read` in the `check_format`, `check_python_floor`, `test` and `publish` workflows, which previously inherited the repository's default token permissions. The PyPI publish job keeps its own `id-token: write` / `contents: write` grant (PR [#527](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/527))

## 2.0.9

### Changed
- Update the BlueField DPU bootstream installed by `Component.component_configure_commands` from `bf-bundle-2.9.1-40_24.11_ubuntu-22.04_prod.bfb` (DOCA 2.9.1) to `bf-bundle-3.4.0-92_26.04_ubuntu-24.04_64k_prod.bfb` (DOCA 3.4.0), for `NIC_ConnectX_7_100`, `NIC_ConnectX_7_400` and `NIC_BlueField2_ConnectX_6` (Issue [#516](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/516))

## 2.0.8

### Fixed
- Fix `ImportError: cannot import name 'UTC' from 'datetime'` when installing on Python 3.10. `requires-python` claimed `>=3.10`, but `fablib/slice.py` and `fablib/fablib.py` use `datetime.UTC`, which is Python 3.11+. Python 3.10 was never actually supported — the CI matrix, `[tool.ruff] target-version`, `[tool.mypy] python_version` and `.readthedocs.yaml` all already targeted 3.11 — so `requires-python` is now `>=3.11` and pip will correctly refuse to install on 3.10 instead of failing at import time (Issue [#513](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/513))

### Added
- Add Python version classifiers (3.11, 3.12, 3.13) to `pyproject.toml` so the supported versions are visible on PyPI
- Add `tools/check_python_floor.py`, a `[testenv:min-python]` tox environment, and a "Minimum Python version check" CI workflow. `vermin` verifies that no source file requires a newer interpreter than `requires-python` advertises, and a consistency check keeps the CI matrix, ruff, mypy and Read the Docs in agreement with it — including that the declared floor is actually tested, which is what would have caught the 3.10 breakage before release (Issue [#513](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/513))

## 2.0.7

### Added
- Add Partial Maintenance (`PartMaint`) mode support: the Control Framework now advertises a site as `PartMaint` when only some of its workers are in maintenance. `get_random_sites()` and node validation keep `PartMaint` sites eligible (their healthy hosts can still take VMs), host state now reflects the effective per-worker maintenance carried on the BQM worker nodes (so hosts inherit a site-wide `Maint`/`PreMaint`), and `fabric-cli` colors the `Maint`/`PreMaint`/`PartMaint` states (PR [#512](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/512))
- Add S3 (Ceph RGW) support to `FablibManager`: `get_s3_credentials()` fetches or mints the caller's access keypair and can write ready-to-use aws-cli / s3cmd / env config, and `list_s3_buckets()` lists the buckets they own. Backed by the new `fabrictestbed_extensions/utils/ceph_s3_utils.py`
- Add `parse_ip_addr_json()` module-level helper for extracting IPs from `ip -j addr show` JSON output (Issue [#296](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/296))
- Add unit tests for IP address parsing in `tests/unit/test_interface_ip.py` (Issue [#296](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/296))
- Add ruff linter configuration with `E`, `F`, `W`, `I`, `UP` rule sets (Issue [#73](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/73))
- Add `[testenv:lint]` tox environment for ruff linting checks (Issue [#73](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/73))
- Add gradual mypy configuration in `pyproject.toml` (Issue [#73](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/73))

### Fixed
- Fix the failing "Code formatting checks" job by recording `[tool.isort] profile = "black"` in `pyproject.toml` and reformatting the 18 files left inconsistent. CI runs `isort --profile black`, but nothing in the repo declared that profile, so a bare `isort` used its own default and black rejected the result
- Fix all Read the Docs builds failing: `.readthedocs.yaml` requested the retired `ubuntu-20.04` build image, which fails config validation before any build step runs. Moved to `ubuntu-24.04`
- Fix `FacilityPort.new_facility_port()` multi-VLAN interface index bug — `index` was never incremented, causing all interfaces to be named `iface-1` when multiple VLANs were passed
- Fix `Crinkle.post_boot_config()` failing to complete a file upload due to an incorrect hardcoded file path.
- Fix `Interface.get_ips()` to correctly parse `ip -j addr show` output via new `_get_ip_addr_json()` helper (Issue [#296](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/296))
- Fix bare `except:` in `Interface.get_ip_addr()` — now catches only `ValueError`/`TypeError` and logs to debug (Issue [#296](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/296))
- Fix `Interface.get_ip_addr_ssh()` crash when `addr_info` is empty (Issue [#296](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/296))

### Changed
- Update `fabrictestbed` dependency to 2.0.8, which brings `fabric-fim` 2.0.0 with the `PartMaint` maintenance state (PR [#512](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/512))
- Migrate integration tests to use `slice_factory` fixture for automatic cleanup: `test_hello_fabric.py`, `test_list_resources.py`, `test_fablib_node.py`, `test_modify.py`, `test_L2_reconfig_post_reboot.py`, `test_fabnetv4_ext.py`, `test_find_resource_slot.py` (Issue [#244](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/244))
- Convert integration tests from `unittest.TestCase` to pytest-native style with shared fixtures (Issue [#244](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/244))
- Replace black + isort with ruff for code formatting and import sorting (Issue [#73](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/73))
- Modernize type annotations: `List[X]` → `list[X]`, `Dict[K,V]` → `dict[K,V]`, `Tuple[...]` → `tuple[...]`, `Optional[X]` → `X | None`, `Union[A, B]` → `A | B` across all fablib source files (Issue [#372](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/372))
- Add `from __future__ import annotations` to `config/config.py` (Issue [#372](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/372))

## 2.0.6

### Changed
- Update `fabric_fss_utils` dependency to 1.7.0

## 2.0.4

### Added
- Added the Crinkle network debugger from the [CREASE](https://crease.cs.iit.edu/) project.
- Add `Constants.COMPONENT_MODELS` frozenset for offline validation by external tools (Issue [#466](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/466))
- Add `payload` keyword argument to `FablibException` so exceptions can carry structured error data (Issue [#465](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/465))
- Add slice state checks to `Component.configure()` and `Component.configure_nvme()` — raise `SliceStateError` if node is not Active (Issue [#464](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/464))
- Add `DeprecationWarning` to `Interface.get_os_interface()` with `stacklevel=2` (Issue [#293](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/293))
- Add `stacklevel=2` to existing `DeprecationWarning` in `verify_and_setup()` (Issue [#293](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/293))
- Add bastion SSH config file existence warning in `Node.get_ssh_command()` (Issue [#297](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/297))
- Add bastion key passphrase to SSH connection in `Node._get_ssh_connection()` (Issue [#135](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/135))

### Fixed
- Fix `Slice.build_error_exception_string()` string duplication bug (was prepending `exception_string` to itself)
- Fix `Interface.get_ip_addr_ssh()` return type annotation — now `Optional[Union[str, list]]` with explicit `return None` in except block (Issue [#295](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/295))
- Fix `Node.add_storage()` failing validation when `validate=True` — skip NAS storage in host-level component checks (Issue [#460](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/460))
- Fix SSH error handling in `Node.execute()` — catch `PasswordRequiredException` and `AuthenticationException` immediately instead of retrying (Issues [#292](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/292), [#298](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/298))
- Fix log handler cleanup in `FablibManager.close()` to avoid `ResourceWarning` from unclosed file handles (Issue [#201](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/201))
- Fix inconsistent singular getter behavior — `Slice.get_network()`, `Node.get_interface()`, `NetworkService.get_interface()`, `FacilityPort.get_interface()`, `Switch.get_interface()` now return `None` by default (backward compatible) and accept `raise_exception=True` to raise `ResourceNotFoundError` instead; a global `FablibManager(raise_on_not_found=True)` setting controls the default for all getters (Issue [#462](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/462))
- Derive `SliceNotFoundError` from `ResourceNotFoundError` so `except ResourceNotFoundError` catches slice-not-found errors too (Issue [#462](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/462))
- Fix `Component.get_interface()` to raise `ResourceNotFoundError` instead of plain `Exception` (Issue [#462](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/462))

### Changed
- Improve `Node.add_storage()` docstring to document `auto_mount` limitation and suggest `enable_storage()` for CephFS (Issue [#461](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/461))
- Add early validation of component permissions against project tags in token — `validate_node()` now checks `COMPONENT_MODEL_TO_TAGS` before submission (Issue [#463](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/463))
- Update `Constants` class docstring to highlight public validation collections (Issue [#466](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/466))

## 2.0.3

### Added
- Add a new `SliceNotFoundError` and use it instead of `Exception` in the `get_slice` method.
- Update to logging in the dependencies

### Fixed
- Fall back to sliver info (`mgmt_ip`) for node management IP when FIM topology does not have it populated
- Add `find_resource_slot()` to FablibManager for finding time windows where specific resources are simultaneously available
- Add resources_calendar() to FablibManager for querying resource availability over time
- Add host support to resource calendar with `show` parameter to filter by sites, hosts, or all

### Changed
- Remove unused dependencies: `numpy`, `recordclass`, duplicate `ipycytoscape`

## 2.0.2

### Added
- Add `storage=True` API for automatic distributed shared storage mounting on slices and nodes (Issue [#485](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/485), PR [#484](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/484))
- Add `node.enable_storage()`, `node.has_storage()`, `node.get_storage_cluster()` methods
- Auto-discover Ceph clusters, generate credentials, and mount CephFS during `post_boot_config()`

### Fixed
- Fix `get_storage_cluster()` returning `None` after `post_boot_config` — persist storage metadata back to orchestrator (Issue [#487](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/487), PR [#486](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/486))
- Auto-detect user's Ceph clusters instead of using all available clusters, preventing `ValueError` when user lacks credentials on some clusters

### Changed
- Move default ceph artifacts directory from `~/ceph-artifacts` to `~/.ceph`
- Update default Ceph manager host to DNS name `ceph-mgr.fabric-testbed.net`
- Improve CephFS path slugs to be human-friendly with collision disambiguation
- Handle Rocky 8/9 and Ubuntu ceph-common installation with correct repos

## 2.0.1

### Changed
- Incorrect route for FabNetv4/FabNetv6 on rocky images (Issue [#481](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/481))

## 2.0.0

### Changed
- Fix for when reporting management interface from OS for IPv6 on rocky nodes (Issue [#471] PR [#470](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/470)
- Missed tab spaces from PR#470. This is resolved using PR [#472]
- Improve the performance of several get_ calls through caching (Issue [#453](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/453))
- Enable Fabric token creation via CLI (Issue [#473](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/473))
- MCP friendly API, persistent network config, and bug fixes (Issue [#477](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/477))
- Param to control SSH calls (Issue [#479](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/479))


## 1.9.6

### Changed
- Replace remaining instances of the use of root logger with logging.getLogger("fablib").
- Updated dependency for `cryptography` and `Utils::is_reachable` to work for IPv4/IPv6. (PR [#469](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/469))

## 1.9.5

### Added
- Add the Fabnet external networks subnet as constants to the FablibManager.

### Changed
- Change `setup_logging` to not use the root logger as it alters the logging of the the application consuming the FABRIC API. Use logging.getLogger("fablib") instead.

### Fixed
- Fix typos in docstrings that prevent proper parsing. Some docstrings were missing `:` or new lines. 
- Fix type annotations where `str or node.Node` was used instead of `Union[str, node.Node]` or `str | node.Node`.
- Fix a typo in the docstring of the `get_fim_component` method.
- Prevent setup_logging from removing all pre-existing logging handlers [#458](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/458)

## 1.9.4 
- Fix TLS verify and documentation for Ceph utils (Issue [#451](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/451))
- Ceph Service support (Issue [#450](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/450))

## 1.9.3
- Fix Attestable Switch failing to start and improve its functioning (Issue [#444](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/444))
- Fix Attestable Switch config initialization causing some functions to fail (Issue [#445](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/445))
- SSH config file generation fails (Issue [#447](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/447))

## 1.9.2
- List Nodes fails to list P4 switches (Issue [#436](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/436))
- pip install not working (Issue [#418](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/418))

## 1.9.1
- `get_interfaces()` and `get_interface()` behavior for `NetworkService` and `Node` (Issue [#434](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/434))

## 1.9.0
- Simplifying FPGA Flash workflow - PCI Rescan (Issue [#421](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/421))
- Support Explicit Route Objects (ERO) with Guaranteed QoS in FABlib (Issue [#422](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/422))
- Store policies, images, PTP availability and other transient bits in a pullable file. (Issue [#425](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/425))
- Validate and update configuration as part of object initialization (Issue [#428](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/428))
- fablib.list_links(output='json') results in an exception (Issue [#427](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/427))
- slice.add_facility_port set a default bandwidth 10G (Issue [#419](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/419))
- Blue Field3 support (Issue [#430](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/430))

## 1.8.2

### Fixed
- Display Slice owner information (Issue [#409](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/409))
- Non cloud facility ports should report local_name just like cloud facility ports (Issue [#402](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/402))
- urllib3 deprecated warning (Issue [#397](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/397))
- Improvements for get_interfaces and get_components (Issue [#378](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/378))
- TypeError: Switch.get_interfaces() got an unexpected keyword argument 'output' (Issue([#405](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/405)))
- Exception: Interface not found using Node.get_interface(name) (Issue[#407](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/407))
- Delete Facility port from a slice (Issue [#411](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/411))
- Disable Config VLAN interfaces for SharedPort (Issue [#413](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/413))
- Modify interface bw does not pass bw to network service (Issue [#415](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/415))
- Support for create_ssh_tunnel_config (Issue [#432](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/432))

### Added
- Add support for BlueField NICs (Issue [#399](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/399))

## 1.8.1 - 01/29/2025

### Added
- Support for interactive execution of commands (Issue [#393](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/393)
- Show username for Switch (Issue [#395](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/395))

## 1.8.0 - 01/07/2025

### Added
- Advance Scheduling Improvements (Issue [#388](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/388))
- Support for P4 switches (Issue [#392](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/392))

### Fixed
- Ensure slice key and bastion key names are not identical (Issue [#389](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/389))

## [1.7.4] - 11/05/2024

### Added
- Missing docstrings in network_service module (Issue [#313](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/314))
- Artifact Manager Support (Issue [#358](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/358))
- FabNet user specified subnets (Issue [#361](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/361))
- Print a hint when bastion probe fails (Issue [#363](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/363))
- Missing docstrings in resources module (Issue [#315](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/315))
- Missing docstrings in slice module (Issue [#316](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/316))
- Missing docstrings in component module (Issue [#317](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/317))
- Missing docstrings in fablib module (Issue [#319](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/319))
- Missing docstrings in fablib.config module (Issue [#320](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/320))
- Renew Slice leaves the slivers in ActiveTicketed State (Issue [#364](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/364))
- get_management_os_interface and get_dataplane_os_interfaces doesn't take into account IPv6 addresses. (Issue [#362](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/362))
- Disable post boot config for renew (Issue [#373](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/373))
- slice.renew() should pass **kwargs through to slice.submit() (Issue [#374](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/374))
- node.execute() retry parameter is off-by-one (and/or misnamed) (Issue [#375](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/375))
- FacilityPort.show() errors out (Issue [#346](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/346))
- Add support for FPGA model SN1022 (Issue [#382](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/382))
- Node objects returned from slice.get_node(name) are not the same as the node objects returned from slice.get_nodes() (Issue [#380](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/380))
- Multiple calls to fablib.get_slice(name) in the same interpreter yield different objects (Issue [#379](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/379))
- FablibManager.get_slices doesn't return unsubmitted slices created by new_slice() (Issue [#294](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/294))
- Display Project Name in show_config() (Issue [#384](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/384))
- Add support for Attestable Switch from CREASE project (PR [#386](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/386))


## [1.7.3] - 08/05/2024
### Fixed
- Add kali linux user name and prefix subinterface name with Node name (Issue [#356](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/356))

## [1.7.2] - 07/22/2024
### Fixed
- Post Boot config check to run for current slices (PR [#353](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/353))

## [1.7.1] - 07/19/2024

### Fixed
- Use cached resource information unless fresh information explicitly requested (Issue [#352](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/352))

## [1.7.0] - 07/18/2024

### Fixed
- Error *may* be inaccurate or wrong when I issue an invalid configuration. (Issue [#304](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/304))
- Get Device Name and corresponding deprecated function (Issue[#341](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/341))
- Failures when adding interfaces to a network (Issue[#329](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/329))
- Add Facility Port to allow adding multiple interfaces (Issue [#289](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/289))
- validate_config errors out when config directory does not exist (Issue [#299](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/299))
- create_ssh_config adds extra indentation (Issue [#300](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/300))
- Remove duplicate Node.delete() method (Issue [#321](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/321))

## Added
- Missing docstrings in interface module (Issue [#313](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/313))
- Missing docstrings in facility_port module (Issue [#312](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/312))
- Missing docstrings in node module (Issue [#318](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/318))
- Sub Interface Support (Issue [#350](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/350))
- Advanced reservations (Issue [#345](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/345))
- Port Mirroring with Basic NICs (Issue [#343](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/343))
- P4 support (Issue [#340](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/340))
- ERO Support (Issue [#338](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/338))
- List hosts (Issue [#331](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/331))
- AL2S Support (Issue [#325](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/325))
- Deny infeasible slices (Issue [#326](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/326))
- Add display of switch port name to network service table listing (Issue [#152](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/152))

## [1.6.4] - 2024-03-05

### Fixed
- Can't instantiate FablibManager without config file (Issue [#286](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/286))
- Reduce the time taken for the call node.get_ssh_command() (Issue [#280](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/280))
- Allow access to other user's slices in a project (Issue [#279](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/279))
- Allow user to specify Lease End time for Slice creation (Issue [#51](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/51)]
- Ubuntu images need ifaces brought up (Issue [#123](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/123)
- Add/Remove Network Interfaces for Facility Ports (Issue [#284](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/284))

## [1.6.3] - 2024-01-26

### Fixed

- Ability to disable auto refresh tokens (Issue [#277](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/277))
- Use L2STS when connecting two facility ports via L2 (Issue [#275](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/275))

## [1.6.2] - 2024-01-23

### Fixed

- fablib: Using portal sliver keys (Issue
  [#61](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/61),

- Standardize and validate configuration, support for creating ssh keys (Issue
  [#127](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/127),


## [1.6.0] - 2024-01-03

### Fixed

- Fix an error in `Node.list_networks()` (Issue
  [#239](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/239),
  PR [#241](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/241))
- Honor wait_timeout in slice.submit()
  ([#253](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/253))
- Reconfigure on slice update/modify (Issue
  [#261](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/261))

### Added

- Missing docstrings for `Node.add_fabnet()` (PR
  [#240](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/240))
- Offer a hint when bastion probe fails (Issue
  [#246](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/246),
  PR [#247](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/247))
- Version in pyproject.toml (Issue
  [#248](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/248))
- Separate contribution guidelines (Issue
  [#242](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/242),
  [#243](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/243),
  PR [#251](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/251))
- Module docstrings (PR
  [#256](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/256))

### Changed

- Use defaults for FABRIC CM, orchestrator and bastion hosts (Issue
  [#258](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/258))
- Refactor logging setup (Issue
  [#263](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/263))

## [1.5.5]

### Added

- Display and filter by PTP availability at each site based on ARM
  information (PR [#236](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/236)).
- Missing docstrings for Node module (PR
  [#237](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/237))


### [1.5.4] - 2023-08-21

### Changed

- Some optimizations in `list_sites()`, `show_site()`, `get_random_site()`
  (PR [#230](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/230))
- Fix `slice.wait()` to update slice ensuring slice is in `StableOK` or `StableError` state (Issue [#231](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/231))

### Fixed
- Update default username for `defaul_centos9_stream` image (Issue [#227](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/227))

## [1.5.2] - 2023-08-02

### Fixed

- Address a crash when querying NUMA properties. (Issue
  [#191](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/191),
  PR [#192](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/192))

### Changed

- Update list of OS images (PR
  [#202](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/202))
- List Facility Ports updated to include additional parameters (Issue
  [#210](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/210))
- Fail early when connection with bastion host fails (Issue
  [#151](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/151))
- Overhaul API docs (PR
  [#217](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/217),
  issue [#215](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/215))
- Update/reformat API docstrings (PR
  [#220](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/220))

### Added

- Add/update integration tests (Issues
  [#184](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/184),
  [#186](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/186),
  PR [#187](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/187))
- Make Network Interface Config Idempotant
  (Issue [#205](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/205))
- Methods added to retrieve SSH keys for bastion and sliver (PR
  [#207](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/207))
- Support for PortMirror service (PR
  [#214](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/214))
- Support for CPU Pinning and Numa tuning (Issue [#221](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/221))

### Removed

- Remove unused `AbcFabLIB` class (Issue
  [#117](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/117))


## [1.4.4] - 2023-05-21

### Fixed

- Changed some error that were printing to stdout to log instead.

### Added

- Added a get_public_ips call to NetworkService for user to get list of public IPs assigned to their FabNetExt


## [1.4.3] - 2023-04-22

### Fixed

- The interface.get_ip_addr() fuction now returns address strings for devs that were manually configured.

## [1.4.2] - 2023-04-21

### Added

- Support new GPU models has been added (PR
  [#122](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/122)).
- Support for maintenance mode (PR
  [#137](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/137/),
  issues
  [#120](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/120),
  [#125](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/125))
- Userdata support.
- Automatically assigning IPs, depending on mode.
- Support for post-boot configuration.  Files or directories can be
  uploaded post-boot, and commands can be submitted to be run
  post-boot.
- A way to define layer-2 networks.
- A way to query link and facility port information
- Added function to make IP address of node publicly routable with external networking. `make_ip_publicly_routable`
- Streamlined polling after a submit to reduce load on the control framework
- Added easy, one-line "add_fabnet" functionality simple L3 networks
- ipython 8.12.0 is added as a direct dependency; this is a short-term
  workaround until FABRIC's JupyterHub is updated.

### Changed

- Fablib now uses pyproject.toml for specifying packaging metadata
  instead of setup.py and friends (issue
  [#74](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/74)).
- Make configure_nvme() more generic (PR
  [#126](https://github.com/fabric-testbed/fabrictestbed-extensions/pull/126)).



### Fixed

- Fixed an issue with auto network configuration executing twice
- Fablib will now fail early when required configuration is missing
  (issue
  [#69](https://github.com/fabric-testbed/fabrictestbed-extensions/issues/69)).
- A workaround for Debian/Ubuntu nmcli transition.

## [1.3.4] - 2023-01-19

### Fixed

- FABLIB: Better clean up of SSH connections to bastion proxy.


## [1.3.3] - 2022-12-01


### Added
- FABLIB:  Show and list functionallity for all resource object types.

### Changed

- FABLIB:  Now leaves network manager for management iface but does not manage other ifaces

### Fixed

- FABLIB: node.upload_directory now uses correct temporary file names


## [1.3.2] - 2022-10-25

Older changes are not included in change log.
