# Reaching Magpie from outside your home

Magpie answers only on your home network and on Tailscale. These are the two ways to reach it from elsewhere.
Don't forward its port on your router: there would be no encryption.

After either one, open Settings > Alerts and set **Address of Magpie** to the new address, so links in alerts work.

## Tailscale (recommended)

A free private network between your own devices. Nothing is open to the internet.

1. Install it on the server, and sign in with the link it shows:

```bash
curl -fsSL https://tailscale.com/install.sh | sudo sh
```

```bash
sudo tailscale up
```

2. Install the Tailscale app on your phone and sign in to the same account.
3. Ask for the server's address:

```bash
tailscale ip -4
```

4. On your phone, open `http://THAT-ADDRESS:6247`. Use your own port if it's a different one.

Tailscale encrypts the connection, so plain `http` is fine here. If you'd like an `https` address with a name
instead, run this and open the address it prints. Tailscale may first ask you to turn on HTTPS for your account.

```bash
sudo tailscale serve --bg 6247
```

## Your own domain, with a reverse proxy

This puts Magpie's login page on the internet, so use a long, unique password. You need a domain that points to your
home, and ports 80 and 443 forwarded to this server.

1. Add these lines to `/var/lib/magpie/.env`:

```
MAGPIE_HOST=127.0.0.1
MAGPIE_ALLOW_PUBLIC=1
MAGPIE_SECURE_COOKIE=1
```

They make Magpie reachable only through the proxy, let it answer visitors from outside, and keep your login cookie on
encrypted connections. You can then no longer sign in through the plain `http` address.

2. Restart it:

```bash
sudo systemctl restart magpie
```

3. Set up **one** proxy.

**Caddy** gets its certificate by itself. In `/etc/caddy/Caddyfile`:

```
magpie.example.com {
    reverse_proxy 127.0.0.1:6247
}
```

**nginx**, with a certificate you already have:

```
server {
    listen 443 ssl;
    server_name magpie.example.com;
    ssl_certificate     /path/to/fullchain.pem;
    ssl_certificate_key /path/to/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:6247;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

All three headers matter. Without `Host`, every button is refused. Without `X-Forwarded-For`, the limit on wrong
passwords can't tell visitors apart.

**With Docker**, or a proxy on another machine, Magpie also has to know which proxy to believe. Set
`FORWARDED_ALLOW_IPS` to the proxy's address in the `environment` part of `compose.yaml`, and don't publish Magpie's
port to the network: use `"127.0.0.1:6247:6247"`.
