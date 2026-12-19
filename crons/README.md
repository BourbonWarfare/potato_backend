# Server Cron jobs

## Creating a new Cron
All crons are loaded once a second from the `cron` subfolder of the server. Each cronfile must be prefixed with `cron_`, otherwise it will not be registered.
A valid cronjob is inherited from `cron.cron.Base`, and implemented.

The cron job will be instantiated right before it is run. If you want to make requests, the `async_run` function has an `aiohttp` session object passed in with
pre-registered auth headers.

Only one cron job will be loaded from each file. It is not guaranteed the same cron will be loaded every time

## Workshop mod updates

`cron_find_out_of_date_mods` notifies about every out-of-date Workshop mod it finds. It requests an automatic update
for a mod only when at least one configured server uses it. The backend checks **every** affected server before
stopping any: each must be offline (according to managed process status), or both tagged `safe` and reporting zero
players. An unreachable player-count query is not evidence that a running server is empty. Previously offline servers
are not started by the update. The existing manual and scheduled mod-update routes do not use this guard.

Opt a server into automatic updates while online by adding its tag to that server's TOML file and reloading the server
configuration. Untagged servers still qualify while offline. The cron account needs `role:can_manage_server` to call the
guarded update endpoint.

```toml
[server]
tags = ["safe"]
```

The existing `arma_server` event `found out of date mods` still sends `{"mods": [...]}` and keeps the existing Workshop
fields. Each mod now also includes:

- `affected_servers`: configured server names (an empty array means unused; `null` means impact could not be determined).
- `auto_update`: `updated` (completed), `deferred` (not eligible), `not_updated` (the backend no longer found an available
  update when it rechecked), or `failed` (the cron could not confirm the update outcome).

A completed update also emits the existing `updated_mods` event. The Discord bot can continue using the existing fields
until it is ready to display the new ones.

## Interfacing with POTBOT
You cannot communicate with POTBOT directly. Instead, all messages must be sent as a `POST` to `/api/v1/realtime`. View that endpoints documentation for more
information.
