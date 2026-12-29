#!/bin/bash
# Creates an Android upload key and stores it only in AWS Secrets Manager. Prints the ARN of the secret.
# usage: create-upload-key.sh <secret name> <organization name>
set -euo pipefail
if [ $# -ne 2 ]; then echo "usage: $0 <secret name> <organization name>" >&2; exit 2; fi
umask 077
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
export KEY_PASSWORD
KEY_PASSWORD=$(openssl rand -hex 24)
openssl req -x509 -newkey rsa:4096 -sha256 -days 10950 -nodes -keyout "$dir/key.pem" -out "$dir/cert.pem" -subj "/CN=Upload Key/O=$2" 2>/dev/null
openssl pkcs12 -export -inkey "$dir/key.pem" -in "$dir/cert.pem" -name upload -out "$dir/upload.p12" -passout env:KEY_PASSWORD \
  -keypbe AES-256-CBC -certpbe AES-256-CBC -macalg sha256
node -e '
  const fs = require("fs"), dir = process.argv[1];
  fs.writeFileSync(dir + "/secret.json", JSON.stringify({
    keystore_base64: fs.readFileSync(dir + "/upload.p12").toString("base64"), password: process.env.KEY_PASSWORD, alias: "upload" }));
' "$dir"
aws secretsmanager create-secret --name "$1" --description "Android upload key" --secret-string "file://$dir/secret.json" --query ARN --output text
