#!/bin/bash
# Source this file (". release/pipeline/restore-keystore.sh") so that the exported variables stay in the build shell.
# Reads the secret $KEYSTORE_SECRET_ARN (JSON: keystore_base64, password, alias), writes the upload key to
# /tmp/upload.p12 and sets UPLOAD_KEYSTORE, UPLOAD_KEYSTORE_PASSWORD and UPLOAD_KEY_ALIAS.
# The password is never printed, and the key stays outside out/. The buildspec deletes it when the build ends.

if [ -z "${KEYSTORE_SECRET_ARN:-}" ]; then echo "KEYSTORE_SECRET_ARN is not set" >&2; return 1; fi

_secret_file=/tmp/keystore-secret.json
rm -f "$_secret_file" /tmp/upload.p12
(
  umask 077
  aws secretsmanager get-secret-value --secret-id "$KEYSTORE_SECRET_ARN" --query SecretString --output text > "$_secret_file"
) || { echo "cannot read the upload key from Secrets Manager" >&2; rm -f "$_secret_file"; return 1; }

# Prints the alias and the password on two lines; both go into variables, not into the log.
_fields=$(
  umask 077
  node -e '
    const fs = require("fs");
    const s = JSON.parse(fs.readFileSync(process.argv[1], "utf8"));
    for (const k of ["keystore_base64", "password", "alias"]) {
      if (typeof s[k] !== "string" || !s[k]) { console.error("the secret has no " + k); process.exit(1); }
    }
    fs.writeFileSync("/tmp/upload.p12", Buffer.from(s.keystore_base64, "base64"), { mode: 0o600 });
    process.stdout.write(s.alias + "\n" + s.password);
  ' "$_secret_file"
) || { echo "cannot parse the upload key secret" >&2; rm -f "$_secret_file" /tmp/upload.p12; return 1; }
rm -f "$_secret_file"

export UPLOAD_KEYSTORE=/tmp/upload.p12
export UPLOAD_KEY_ALIAS="${_fields%%$'\n'*}"
export UPLOAD_KEYSTORE_PASSWORD="${_fields#*$'\n'}"
unset _fields _secret_file

# Open the key now rather than find out in Gradle that it cannot be opened.
keytool -list -storetype pkcs12 -keystore "$UPLOAD_KEYSTORE" -storepass:env UPLOAD_KEYSTORE_PASSWORD -alias "$UPLOAD_KEY_ALIAS" > /dev/null \
  || { echo "the upload key cannot be opened" >&2; return 1; }
echo "upload key restored (alias $UPLOAD_KEY_ALIAS)"
