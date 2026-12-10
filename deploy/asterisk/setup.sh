#!/bin/sh
# Writes generated/pjsip.conf and generated/ari.conf from the project's .env.
set -eu
cd "$(dirname "$0")"
ENV_FILE=../../.env
value() { grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2- ; }

LAN_IP="${SIP_LAN_IP:-$(value SIP_LAN_IP)}"
[ -n "$LAN_IP" ] || LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
SIP_EXTENSION="${SIP_EXTENSION:-$(value SIP_EXTENSION)}"; SIP_EXTENSION="${SIP_EXTENSION:-1001}"
SIP_PASSWORD="${SIP_PASSWORD:-$(value SIP_PASSWORD)}"
ARI_USER="${ARI_USER:-$(value ARI_USER)}"; ARI_USER="${ARI_USER:-calleb}"
ARI_PASSWORD="${ARI_PASSWORD:-$(value ARI_PASSWORD)}"

[ -n "$LAN_IP" ] || { echo "Could not find the Mac's LAN IP; set SIP_LAN_IP in .env" >&2; exit 1; }
[ -n "$SIP_PASSWORD" ] && [ -n "$ARI_PASSWORD" ] || { echo "Set SIP_PASSWORD and ARI_PASSWORD in .env" >&2; exit 1; }

mkdir -p generated
for name in pjsip ari; do
  sed -e "s|@LAN_IP@|$LAN_IP|g" -e "s|@SIP_EXTENSION@|$SIP_EXTENSION|g" -e "s|@SIP_PASSWORD@|$SIP_PASSWORD|g" \
      -e "s|@ARI_USER@|$ARI_USER|g" -e "s|@ARI_PASSWORD@|$ARI_PASSWORD|g" "templates/$name.conf" > "generated/$name.conf"
done
chmod 600 generated/*.conf
echo "Asterisk config written. Softphone: server $LAN_IP:5060, user $SIP_EXTENSION, password from SIP_PASSWORD."
