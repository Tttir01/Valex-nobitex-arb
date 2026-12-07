# Iran exchange egress bridge (WireGuard + authenticated CONNECT proxy)

This is a **real network relay**, not IP spoofing. Exchange API traffic exits from the
public IPv4 address assigned to an Iran-located VPS. The exchange must permit this
connection under its current terms and account-security rules. Do not use this to
evade a restriction or verification requirement imposed by an exchange.

## Architecture

```text
Persistent scanner / Telegram worker
        |
        | WireGuard private tunnel
        v
Iran VPS: tinyproxy (HTTP CONNECT + BasicAuth, bound only to wg0)
        |
        | HTTPS to exchange APIs
        v
Wallex / Nobitex
```

The proxy must never be exposed as an unauthenticated public proxy. Bind it only to
the WireGuard interface, permit only the scanner peer address, require a unique
strong proxy username/password, and firewall the proxy port from the public NIC.

## Application configuration

The exchange HTTP adapters and Wallex WebSocket depth adapter support the optional
environment variable:

```text
EXCHANGE_HTTPS_PROXY=http://USERNAME:PASSWORD@10.66.0.1:8888
```

Use the actual private WireGuard address of the Iran VPS. URL-encode special
characters in the username/password. Store this value only as a deployment secret;
never commit it. It routes exchange API HTTP(S) and Wallex WSS through the proxy.
Telegram Bot API traffic is deliberately not routed through this exchange-only
proxy.

If the variable is absent, the application connects directly. If the URL is
malformed or lacks authentication, the exchange client fails closed.

## Server prerequisites

You must supply an Iran VPS with:
- a public IPv4 address actually geolocated to Iran;
- Ubuntu 22.04/24.04 or compatible Linux, root access, and UDP WireGuard port access;
- a provider/network that permits the required traffic;
- a stable public IP accepted by the exchanges' IP controls.

Do not assume a VPS provider's marketing location proves IP geolocation. Confirm the
address with the exchange and a reputable IP geolocation source before changing any
API allowlist.

## WireGuard addressing example

Use a dedicated private subnet and generate unique keys on each peer. The example
below uses:
- Iran VPS tunnel address: `10.66.0.1/24`
- scanner host tunnel address: `10.66.0.2/32`
- WireGuard UDP listen port: `51820`

Server `/etc/wireguard/wg0.conf` (replace all placeholders; do not reuse keys):

```ini
[Interface]
Address = 10.66.0.1/24
ListenPort = 51820
PrivateKey = <IRAN_VPS_WIREGUARD_PRIVATE_KEY>

[Peer]
PublicKey = <SCANNER_HOST_WIREGUARD_PUBLIC_KEY>
AllowedIPs = 10.66.0.2/32
```

Scanner host peer configuration:

```ini
[Interface]
Address = 10.66.0.2/32
PrivateKey = <SCANNER_HOST_WIREGUARD_PRIVATE_KEY>

[Peer]
PublicKey = <IRAN_VPS_WIREGUARD_PUBLIC_KEY>
Endpoint = <IRAN_VPS_PUBLIC_IPV4>:51820
AllowedIPs = 10.66.0.1/32
PersistentKeepalive = 25
```

This routes only the bridge address through WireGuard, not all host traffic. Install
and start WireGuard using your host's supported network manager/systemd. Confirm
`ping 10.66.0.1` from the scanner host before configuring the proxy.

## tinyproxy server policy

Install tinyproxy from the supported Ubuntu repository and configure it to:
- listen on `10.66.0.1` only (never `0.0.0.0`);
- use TCP port `8888`;
- allow only scanner peer `10.66.0.2`;
- require BasicAuth with a newly generated high-entropy password;
- permit CONNECT only to port `443`;
- log connection metadata without credentials or API headers.

Example directives (set a unique password locally; do not commit it):

```text
Port 8888
Listen 10.66.0.1
Timeout 600
Allow 10.66.0.2
BasicAuth <UNIQUE_PROXY_USERNAME> <LONG_RANDOM_PROXY_PASSWORD>
ConnectPort 443
```

Validate the installed tinyproxy version's config syntax, restart it, and verify
its listening socket is exactly `10.66.0.1:8888`. At the firewall, allow UDP
51820 on the public interface and TCP 8888 only on `wg0`; deny TCP 8888 on the
public interface. Never publish the proxy port to the internet.

## Validation before use

1. Bring up WireGuard on both peers and confirm the private tunnel.
2. Confirm tinyproxy listens only on the WireGuard IP.
3. From the scanner host, request an HTTPS IP-check endpoint through the proxy and
   verify the reported public address is the Iran VPS address.
4. Check the proxy's public address is permitted by Wallex and Nobitex.
5. Set `EXCHANGE_HTTPS_PROXY` as a secret on the persistent scanner host.
6. Run read-only market and balance checks only. Do not enable order placement.

## Deployment limitation

The repository can configure the application to use the bridge, but it cannot
create an Iran VPS or install WireGuard/tinyproxy without the VPS provider, server
address, and authorized server access. GitHub-hosted Actions runners are ephemeral
and do not automatically join this private WireGuard network. The persistent
scanner/Telegram worker must run on a host where the WireGuard peer can be installed.
