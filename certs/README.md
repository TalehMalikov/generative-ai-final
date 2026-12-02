# certs

`ca.pem`, `server.pem` and `server-key.pem` are made by `scripts/gen-certs.sh`:

- `ca.pem`: our own certificate authority (CA). The validator trusts only this.
- `server.pem` and `server-key.pem`: the backend's certificate for the name `backend`
  (also `localhost` and `127.0.0.1` for testing from the host), signed by the CA.

The CA's private key is deleted when the script finishes and is never committed.
To make new ones, run `bash scripts/gen-certs.sh`. See Certificates in the README.
