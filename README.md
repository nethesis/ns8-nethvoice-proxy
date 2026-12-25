# ns8-nethvoice-proxy

NS8 NethVoice proxy module, a SIP and RTP proxy allows multiple instances of
NethVoice to be hosted on the same Node.
The proxy uses Kamailio and rtpengine as core components.

This module is developed by [evoseed](https://evoseed.io/) and maintained by Nethesis.
Most of the development is tracked privately inside [evoseed portal](https://nethesis.evoseed.it/).

## Module overview

```mermaid
flowchart LR
subgraph Host Network
    subgraph Proxy[NethVoice Proxy Module]
        Kamailio
        RTPengine
    end
    subgraph NethVoice1[NethVoice Module 1]
        Kamailio -- Custom sip ports --> Asterisk1[Asterisk]
        RTPengine -- Custom port range --> Asterisk1[Asterisk]
    end
    subgraph NethVoiceN[NethVoice Module N]
        Kamailio -- Custom sip ports --> AsteriskN[Asterisk]
        RTPengine -- Custom port range --> AsteriskN[Asterisk]
    end
    NethVoice1 -.-> NethVoiceN
end
sip>SIP Connections]-- Standard SIP ports --> Kamailio
rtp>RTP Flows]-- 10000-20000 --> RTPengine
```

## Install

Instantiate the module with:

    add-module ghcr.io/nethesis/nethvoice-proxy:latest 1

The output of the command will return the instance name.
Output example:

    {"module_id": "nethvoice-proxy1", "image_name": "nethvoice-proxy", "image_url": "ghcr.io/nethesis/nethvoice-proxy:latest"}

## Configure

Let's assume that the nethvoice-proxy instance is named `nethvoice-proxy1`.

Launch `configure-module`, by setting the following parameters:

- `fqdn`: name of Let's Encrypt certificate to use for Secure SIP connections, the phones must be
   configured to use this domain name as server SIP.
- `addresses`: configure the IP where the proxy will receive SIP and RTP connections/streams.
  - `address`: IPv4 address that is expected to receive VoIP traffic, **mandatory**.
  - `public_address`: public IPV4 address that is expected to receive
    VoIP traffic, in case of NAT.
- `sip_port`: port of SIP over UDP and TCP for phones, gateways and trunks,
  optional. Default `5060`.
- `sips_port`: port of SIP over TLS for phones, gateways and the mobile app,
  optional. Default `5061`.

Example:

    api-cli run module/nethvoice-proxy1/configure-module --data '{"fqdn": "example.com", "addresses": { "address": "192.168.1.1", "public_address": "1.2.3.4" }}'

### SIP ports

`sip_port` and `sips_port` change only the ports devices connect to: the
firewall, the Kamailio listeners on the public (or private, behind NAT)
address and the advertised address follow them. The service network toward
NethVoice keeps port 5060, and the local listeners of the NAT scenario keep
6060/6061. The two values must be between 1024 and 9999, below the RTP
range 10000-20000, must differ and cannot be 6060 or 6061.
A port that another service already uses on the proxy address is refused.
After the restart, `configure-module` waits for Kamailio to listen on the new
ports and fails if it does not, before the ports are published.

The ports are published in the service discovery records
(`module/nethvoice-proxyX/srv/{tcp,udp}/sip`) as `sip_port` and `sips_port`,
next to `port`, the port of the service network. NethVoice reads them to
provision phones, gateways and the mobile app.

    api-cli run module/nethvoice-proxy1/configure-module --data '{"fqdn": "example.com", "addresses": { "address": "1.2.3.4" }, "sip_port": 5070, "sips_port": 5071}'

## NAT scenario: local networks support

In on-premise installations where NethServer 8 is behind NAT
(`public_address` differs from `address`), Kamailio normally advertises
the public IP in SDP for all clients. Local clients (phones on the same
LAN) must then reach NethVoice through the public IP, which requires
hairpin NAT firewall rules — complex to configure and often unfeasible.

By providing the optional `local_networks` parameter the proxy avoids the
need for hairpin NAT by automatically:

1. Adding Kamailio listeners on ports **6060** (SIP/TCP/UDP) and **6061**
   (SIPS/TLS) bound to the private IP.
2. Creating firewall port-forwarding rules that redirect traffic arriving
   on the SIP ports (5060/5061 by default) **from local network sources** to
   6060/6061.
3. Configuring Kamailio to select `PRIVATE_IP:6060` as the outbound socket
   for destinations inside local networks, so the **private IP is
   advertised in SDP** for local clients — eliminating hairpin NAT.

Remote clients are unaffected and continue to use the SIP ports with
the public IP in SDP.

The network directly attached to `address` is detected automatically from
the address and prefix of its interface. Additional subnets can be declared explicitly via
`local_networks`.

Example:

    api-cli run module/nethvoice-proxy1/configure-module --data \
      '{"fqdn": "proxy.example.com",
        "addresses": {"address": "192.168.1.1", "public_address": "1.2.3.4"},
        "local_networks": ["192.168.1.0/24", "10.0.0.0/8"]}'

The `local_networks` field accepts an array of CIDR-notation IPv4 subnets;
an address without prefix is a single host. A network with prefix `0` is
refused, unless it is already saved or comes from a backup. In the UI it is the *Local
networks* field of the *Advanced* tab of the settings, one network per
line; the field is shown when a public address is set.
Port-forwarding rules are applied and removed automatically when the
configuration is updated or the module is destroyed.

## Proxy bypass

Some local gateways and trunks do not work through the proxy. The optional
`bypass_sources` parameter of `configure-module` sends their SIP traffic
straight to a NethVoice instance running on the same node as the proxy.
In the UI it is the *Proxy bypass* list of the *Advanced* tab of the
settings.

Each item has the IPv4 address of the device and the NethVoice instance
that receives its traffic:

    api-cli run module/nethvoice-proxy1/configure-module --data \
      '{"fqdn": "proxy.example.com",
        "addresses": {"address": "192.168.1.1", "public_address": "1.2.3.4"},
        "bypass_sources": [{"address": "192.168.1.245", "module_id": "nethvoice1"}]}'

For each item the module creates two firewall rich rules, both with
priority `-10`:

1. a redirect of the SIP port of the proxy, over UDP, to the SIP port of
   the NethVoice instance. The priority places it before the redirect
   rules of the local networks, which have none: without it, a device
   inside a local network keeps reaching Kamailio. The rule matches only
   the address the proxy listens on, so the traffic the device sends to
   another address of the node is left alone.
2. an accept rule for the SIP port of the instance. Asterisk writes that
   port in its `Contact` header, so the device sends there the requests
   that follow the first one, such as `ACK` and `BYE`. Without it an
   inbound call is closed after 32 seconds.

The SIP port of the instance comes from its `sip` service over UDP. The
rules follow the changes of the SIP port and of the address of the proxy,
and they are removed when the item is removed or the module is destroyed.
When the instance moves its SIP port it publishes the
`pbx-settings-changed` event, and the proxy moves both rules to the new
port. When the instance is removed from the cluster, the `module-removed`
event removes its items and their rules: the node gives the SIP port of
the instance to another module. The event is followed only when the
cluster publishes it. The rules of an instance that is not found
on the node are removed in any case, and its items stay in the list until
the next `configure-module`.

The rules that are, or may be, in the firewall are recorded in the
`bypass_rules.json` file of the module state, before and after each
firewall change: a `configure-module` that fails halfway does not leave
rules behind, because the next one removes them. The file is not part of
the backup. `configure-module`, `destroy-module` and the event handlers
take the same lock before they read the saved list and change the
firewall, so they never work on a list another one has just replaced.
`destroy-module` also clears the saved list and records that the module is
being removed, so an event handled after it does not create the rules
again, and a `configure-module` with bypass sources that was waiting for
the lock fails. If `destroy-module` fails the module can be configured
again.

The redirect carries the name of the module that created it, in a `log`
element, which is the only free text of a rich rule:

    log prefix="nethvoice-proxy1-bypass" level="debug" limit value="2/d"

firewalld keeps the element in the rule. What it does with it depends on
its version: firewalld 1.3 (Rocky Linux 9) does not log a redirect, while
firewalld 2.3 (Debian 13) writes a line in the kernel log for a packet
that matches the rule, at the `debug` level and with that prefix. The
limit keeps it to a few lines at first, then two a day for each rule. The
module removes at the next firewall change every redirect with its own
name that is not in the list, whatever the address and the SIP port of
the proxy are now. Any other rule is left alone, even one made by hand
with the same priority, destination and port. Do not create rules with
that element by hand.

The update of a NethVoice instance that moves its SIP port rewrites the
target port of every redirect to the old port, the ones of the proxy
bypass too, and can write one back while the proxy is moving or removing
it. The proxy removes such a rule at its next firewall change. It cannot
when it is uninstalled during that update: the redirect stays in the
firewall, and has to be removed by hand with `firewall-cmd`; the name of
the removed module tells which one it is. So do not uninstall the proxy
while a NethVoice instance of the node is updating.

The saved list has the UUID of each NethVoice instance, and
`get-configuration` returns it as `module_uuid` for the backup. On
restore the instance is found by its UUID, because its module ID can
belong to another instance of the new node; an item whose instance is not
on the node is left out.

When the
parameter is not part of the input the saved list is kept; send an empty
list to remove every item. An item whose NethVoice instance is no longer
on the node is dropped at the next `configure-module`.

Only UDP is bypassed. A device that is already sending SIP traffic to the
proxy keeps reaching it until its connection tracking entry expires,
about two minutes after its last packet: stop the device for that time,
or restart the node.

On the NethVoice side the trunk of the device must have no outbound
proxy, and it identifies the device by its IP address.

## Debug

To enable Kamailio debug traces at runtime, run both commands:

    runagent -m nethvoice-proxy1 kamcmd corex.debug 3
    runagent -m nethvoice-proxy1 kamcmd pv.shvSet debug int 1

Debug logging produces a large volume of messages. When troubleshooting is
complete, disable tracing and restore the default logging threshold:

    runagent -m nethvoice-proxy1 kamcmd pv.shvSet debug int 0
    runagent -m nethvoice-proxy1 kamcmd corex.debug 0

These runtime settings reset on restart. See the [Kamailio logging
documentation](modules/kamailio/README.md#logging) for persistent log levels
and other logging controls.

TLS tracing is enabled when NethServer 8 support session is started, to enable it manually, launch

    runagent -m nethvoice-proxy1 kamcmd siptrace.status on 

## Alerts

The built-in alerts are disabled by default. Enable them from the "Alerts"
card of the Settings page, or with:

    api-cli run module/nethvoice-proxy1/set-alerts --data '{"alerts_enabled":true}'

The switch is stored in the `ALERTS_ENABLED` environment variable and is also
accepted by `configure-module` as `alerts_enabled`. While it is off, the
module removes its alert rules; the metrics are still exported. The list of
alerts and their severity cannot be changed.

The module publishes the `ServiceDown` alert for its services: kamailio,
postgres, redis and rtpengine. The `reason` label tells why it fires:

- `stopped`: the service failed, or is enabled and not running, for more than
  10 minutes
- `crash_loop`: systemd restarted it at least 3 times in a short time

The module also publishes `NethVoiceTrunkUnreachable` (critical) for the
trunks it relays for each NethVoice instance. It fires when the last answer
of the provider has been a failure for more than 10 minutes:

- `registration_rejected`: the provider answers with an error (for example
  403); the `$value` is the last SIP code
- `registration_timeout`: the provider does not answer, or cannot be reached
- `qualify_timeout`: the provider of an IP trunk (no registration) does not
  answer the OPTIONS checks of Asterisk. Asterisk counts the 408 sent by the
  proxy as an answer, so only the proxy can see a silent provider. Only a
  provider that answered OPTIONS before is checked: some providers never
  answer OPTIONS but take calls, they get no alert

Labels: `nethvoice` is the NethVoice instance, `trunk` is the To URI of the
REGISTER (`<user>@<domain>`) or of the OPTIONS (`<host>:<port>`). NethVoice publishes the same alert for the
trunks that do not use the proxy.

The alert summary and description also show the trunk name, for example
`Retel_GNR (203.0.113.5:5060)`. The name comes from the
`nethvoice_trunk_proxy_info` series of the NethVoice instance; when it is
missing (older NethVoice, NethVoice metrics not exported) only the `trunk`
label is shown.

Kamailio keeps the last answer in the `nvtrunkreg` htable for 25 hours, and
the last OPTIONS answer in `nvtrunkopt` for 1 hour. The failures that Asterisk
retries expire after 15 minutes: 401, 403, 407, 408 and 5xx for registrations
(Asterisk retries every 10 or 60 seconds by default), 408 for OPTIONS (sent
every minute). The key starts with the
address of the Asterisk that sent the request (`<ip>:<port>|`), mapped to the
NethVoice instance with the dispatcher table. Read them with:

    curl -s -d '{"jsonrpc":"2.0","method":"htable.dump","params":["nvtrunkreg"],"id":1}' http://127.0.0.1:5060/RPC

Limits:

- Only the OPTIONS sent to a contact without user part (`sip:<host>:<port>`)
  are tracked, so phones are left out; an IP trunk whose contact has a user
  part is not checked. Devices registered through the proxy (kept in the
  `nvdevices` htable for 25 hours) are left out too, even when their contact
  has no user part. After a Kamailio restart a device is known again at its
  next registration, which also drops the OPTIONS answers stored for its
  address in the meantime; a de-registration forgets the device.
- When a failing trunk is disabled or deleted in NethVoice, or its user or
  domain is changed, its last answer stays until it expires: the alert clears
  within about 20 minutes (15 minutes plus the export interval). After a
  failure that Asterisk does not retry (for example 404) it stays 25 hours.
- When the retry interval of a trunk is set above 15 minutes, or the
  forbidden retry interval to 0 (Asterisk stops after a rejection), the last
  failure expires and the alert clears while the trunk is still broken.
- The trunks of a removed NethVoice instance are not exported.
- Only UDP trunk registrations and OPTIONS are checked. Over TCP and TLS
  Asterisk sends from a random port, so the proxy cannot tell which NethVoice
  instance the trunk belongs to.
- When the provider stops for good after a fatal answer (for example 404), the
  last answer expires after 25 hours and the alert clears while the trunk is
  still broken.
- The NethVoice instance of a trunk is read from the dispatcher table of
  postgres at every export. While postgres is down or slow, the trunk metrics
  are missing (`nethvoice_proxy_exporter_collector_up{collector="kamailio"}`
  is 0) and a pending alert waits its 10 minutes again.
- A trunk REGISTER whose To URI has no user part gets the `<null>@<domain>`
  label.

The metrics are exported every 5 minutes; check them with
`runagent -m nethvoice-proxy1 export-metrics`. The alerts require core 3.24.0
or later, and the metrics app 1.7.0 or later.

Known limit: moving or cloning the module stops kamailio and postgres on
purpose, while they stay enabled. If the transfer takes more than 10 minutes,
`ServiceDown` with `reason=stopped` fires for them. The alert clears by itself
when the services start again or the old instance is removed.

### Kamailio runtime metrics

Every five minutes the proxy reads three local Kamailio RPCs, including when alerts
are disabled. Each metric below has the prefix `nethvoice_proxy_kamailio_`.

| Collector | Metrics | Interpretation |
| --- | --- | --- |
| `kamailio_tm` | `transactions`, `waiting_transactions` | Current SIP transactions and the subset retained for cleanup after completion. |
| `kamailio_stats` | `shared_memory_free_bytes`, `shared_memory_capacity_bytes`, `tcp_connect_failures_total`, `tcp_resets_total` | Shared memory headroom, failed outbound TCP connects and resets received on established connections. Use a reset-aware increase or rate over several exports for the TCP counters. |
| `kamailio_dispatcher` | `dispatcher_destinations{state}` | Counts loaded entries by active, inactive, trying and disabled state. Several entries may route to one PBX. An active entry can lack a recent reachability probe. |

Each read has a four-second deadline and a 1 MiB reply limit. A failed read
omits that collector's values and sets its `nethvoice_proxy_exporter_collector_up`
to 0. A verified empty dispatcher exports zero in all four states.
NS8 keeps the previous textfile after an export timeout and preserves its
modification time when a successful export produces identical output. Check
the node's `refresh-module-metrics.service` journal for export timeouts.

### RTPengine relay statistics

Every five minutes the proxy reads `list jsonstats` once from RTPengine's local
control socket, including when alerts are disabled. The
`nethvoice_proxy_rtpengine_` families cover current sessions, transcoded media,
uptime in seconds, packet counts, packet processing errors, rejected sessions and
session timeouts by reason. `relayed_packets_total` includes packets counted on
ingress and later dropped, so it can increase even when no packets are forwarded.
For cumulative counters use a reset-aware rate or increase over multiple fresh
exports. Uptime helps identify a restart.

`ports_free` and `ports_capacity` report UDP ports for each configured role
(`internal`, `external`, `local`). Compare free with capacity within a role.
In NAT deployments two roles can use the same physical pool. Metrics apply to the
whole proxy. A failed read sets `nethvoice_proxy_exporter_collector_up{collector="rtpengine"}`
to zero and omits the relay metrics from the next successful export.

## Uninstall

To uninstall the instance:

    remove-module --no-preserve nethvoice-proxy1

## Testing

This module uses the NS8 standard testing infrastructure. For instructions on how to run the test suite locally, refer to the [Running tests locally](https://github.com/NethServer/ns8-github-actions/blob/v1/README.md#running-tests-locally).

## Components

### Kamailio

Kamailio® (successor of former OpenSER and SER) is an Open Source SIP Server
released under GPLv2+, able to handle thousands of call setups per second.
Website: [kamailio](https://www.kamailio.org/w/)

#### Kamailio 6.0 upgrade

The module runs Kamailio 6.0 on Debian 13 (trixie), with OpenSSL 3.5. Older
releases ran Kamailio 5.8 on Ubuntu 20.04.

The Dockerfile pins the exact Kamailio package version, so every build
installs the same release. The Kamailio repository keeps only the newest
release: when upstream publishes a new one, the build fails until
`KAMAILIO_VERSION` in `modules/kamailio/Dockerfile` is bumped to it.

The only database change required by Kamailio 6.0 is the `htable` table:
`key_name` grows from 64 to 256 characters and `key_value` from 128 to 512.
New installations create the table with the new sizes. On existing
installations the `update-module.d/30migrate_kamailio_60_schema` step widens
the columns during the module update. Data is preserved and the step can run
again without changes.

If the step fails, for example because PostgreSQL is not ready, the module
update still completes and Kamailio 6.0 starts with the old column sizes. The
module log reports `Kamailio 6.0 schema migration failed`: update the module
again to retry the step.

To downgrade to Kamailio 5.8, update the instance to a release that ships it,
such as 1.8.1:

    api-cli run update-module --data '{"module_url":"ghcr.io/nethesis/nethvoice-proxy:1.8.1","instances":["nethvoice-proxy1"],"force":true}'

The downgrade reverts the whole module to that release, not only Kamailio:
features and fixes added later are lost too.

Kamailio 5.8 runs with the widened `htable` columns, so the schema does not need
to be reverted. The module keeps `htable` data in memory only, so the column
sizes have no effect on routing.

### Postgres

PostgreSQL is a powerful, open source object-relational database system with over
35 years of active development that has earned it a strong reputation for
reliability, feature robustness, and performance.
Website: [postgresql](https://www.postgresql.org/)

### Redis

The open source, in-memory data store used by millions of developers as a
database, cache, streaming engine, and message broker.
Website: [redis](https://redis.io/)

### RTPengine

The Sipwise NGCP rtpengine is a proxy for RTP traffic and other UDP based media
traffic. It's meant to be used with the Kamailio SIP proxy and forms a drop-in
replacement for any of the other available RTP and media proxies.
Website: [RTPengine](https://github.com/sipwise/rtpengine)

## How to run locally

1. Compile the .env

   ```bash
   cp .env.template .env
   ```

   Edit the .env file and set the correct values

1. Build the docker image and run it

   ```bash
   cd modules/postgres
   make build
   make run && make log

   cd modules/redis
   make build
   make run && make log

   cd modules/rtpengine
   make build
   make run && make log

   cd modules/kamailio
   make build
   make run && make log
   ```

## How to run remotely (DEV or PROD Virtual Machine)

1. Copy in the remote server the `Makefile`
1. Run the `init` stage to creation of `ENV` file and needed folder
   (`only first time`)

   ```bash
   make init
   ```

1. Run all the pods

   ```bash
   make run-all
   ```
