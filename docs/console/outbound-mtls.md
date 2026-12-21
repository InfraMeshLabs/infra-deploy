# OUTBOUND mTLS Entry Point (optional)

An optional HAProxy entry point that accepts OUTBOUND Node connections only over TLS with a client certificate issued by your CA. It is an extra network layer in front of the existing Node authentication: every Node still authenticates with its Node ID + Credential, and a certificate never identifies a Node.

Without the override files below nothing changes.

```text
OUTBOUND Node ──TLS + client cert──▶ HAProxy :8443 ──HTTP──▶ Console   (only /ws/v1/nodes/connect)
Browser / API / inference ──────────▶ HAProxy :8080 ──HTTP──▶ Console   (the OUTBOUND WebSocket is refused here: 403)
```

## Enable

| Stack | Command |
|---|---|
| Single Console | `docker compose -f docker-compose.yml -f docker-compose.outbound-mtls.yml up -d` |
| Active-Passive HA | `docker compose -f docker-compose.ha.yml -f docker-compose.ha.outbound-mtls.yml --env-file .env.ha up -d` |

- **Single Console:** the override adds an HAProxy in front of the Console and removes the Console's published port, so the mTLS entry point cannot be bypassed through it. Switching an existing stack recreates its network (`docker compose down`, then `up -d`; volumes are kept).
- **HA:** the Consoles already publish no port, and HAProxy keeps its normal entry point.
- **Both stacks:** a WebSocket upgrade on the normal entry point (`INFRA_CONSOLE_PORT`) is answered with `403`, whatever the path, and so is any path containing `/ws/` (after URL-decoding, any case). The mTLS entry point serves only `/ws/v1/nodes/connect`; everything else returns `404`.

| Variable | Default | Meaning |
|---|---|---|
| `OUTBOUND_MTLS_PORT` | `8443` | Published port of the mTLS entry point |
| `OUTBOUND_MTLS_CERT_DIR` | `./outbound-mtls` | Host directory with `server.pem` and `client-ca.pem` (read-only mount). Keep it outside this repository. |
| `HAPROXY_OUTBOUND_MTLS_FORWARDED_PORT` | the port HAProxy accepted on | Public port when a load balancer in front changes it (digits only) |
| `INFRAMESH_SUBNET` / `HAPROXY_IP` | `172.30.251.0/24` / `172.30.251.10` | Single stack only: Docker network and HAProxy's fixed address. Keep `INFRAMESH_TRUSTED_PROXIES` equal to `HAPROXY_IP/32`. HA uses `INFRAMESH_HA_SUBNET` as before. |

## Certificates

You run the CA; InfraMesh does not issue or store certificates. The directory contains exactly these two files:

| File | Content |
|---|---|
| `server.pem` | Server certificate chain followed by its unencrypted private key (HAProxy format). The SAN must contain the host name or IP the Nodes use in `INFRAMESH_CONSOLE_URL`. |
| `client-ca.pem` | CA certificate(s) whose client certificates are accepted. Use a CA dedicated to InfraMesh Nodes, not a public or company-wide CA, because every certificate it issues passes the TLS step. |

- Protect the private key: `chmod 600` on the host is enough for a root-run Docker; the container reads it once at start or reload.
- Node certificates need `extendedKeyUsage = clientAuth`. Validity and the chain are checked; an expired certificate, a certificate from another CA, or no certificate fails the TLS handshake before any HTTP request.
- TLS 1.2 or later, ALPN `http/1.1`.

### Node configuration (SDK)

```yaml
inframesh:
  node:
    console-url: https://console.example.com:8443
    outbound:
      ssl-bundle: console
spring:
  ssl:
    bundle:
      pem:
        console:
          keystore:
            certificate: file:/etc/inframesh-node/node.pem
            private-key: file:/etc/inframesh-node/node.key
          truststore:
            certificate: file:/etc/inframesh-node/server-ca.pem   # CA of server.pem
```

The SDK refuses to start when `ssl-bundle` is set but `console-url` is not `https` / `wss`. Hostname verification stays on.

### Rotation

- **Server certificate:** replace `server.pem`, then `docker compose kill -s USR2 haproxy`. New connections get the new certificate immediately. Connected Nodes stay on their existing TLS session until they reconnect; no Node restart is needed as long as the new certificate chains to the CA in their trust store.
- **Client CA:** to switch CAs without an outage, put both the old and the new CA in `client-ca.pem`, reload, move the Nodes to certificates from the new CA, then remove the old CA and reload again.
- **Node certificate:** replace the files on the Node and restart it (the SDK reads the bundle at start).
- `docker compose restart haproxy` also works, but it drops every connection; the Nodes reconnect within seconds.

### Revocation

- No OCSP.
- A CRL is supported by adding `crl-file /usr/local/etc/haproxy/outbound-mtls/crl.pem` to the `bind` line in `haproxy/outbound-mtls.cfg` and reloading after each CRL update. HAProxy then refuses to start or reload while the file is missing, and fails every handshake once the CRL has expired, so keep it current.
- Revoking a certificate does not close existing connections; to cut a Node off immediately, revoke its Credential in the Console as well (revoking disconnects a Node connected with it - [Credential Compromise](security.md#credential-compromise)).

## What it does not do

- It does not replace Node Credentials, and the Console does not read the client certificate.
- It does not encrypt the HAProxy → Console hop. That hop stays inside the Docker network, as with the normal entry point.
- The Console does not require OUTBOUND connections to come through this entry point. Exposure is limited by the deployment: no published Console port, and the WebSocket refused on the normal entry point.
- TLS for browsers and the API is not added here; terminate it in front of `INFRA_CONSOLE_PORT` as before ([TLS](security.md#tls)).
