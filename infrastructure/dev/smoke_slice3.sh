#!/usr/bin/env bash
# Live HTTP smoke for Slice 3 against the seeded dev site (synthetic users). Run inside the bench container.
set -u
B=http://localhost:8000; H="Host: tc.localhost"; PW="${TC_SEED_PASSWORD:-dev-only-Passw0rd!}"; M=$B/api/method/tesseract_central.api
login() { rm -f /tmp/cj_$1; curl -s -H "$H" -c /tmp/cj_$1 -X POST $B/api/method/login -d "usr=$1@tc-synth.example" --data-urlencode "pwd=$PW" -o /dev/null; }
csrf() { curl -s -H "$H" -b /tmp/cj_$1 $B/tc | grep -o 'csrf_token = "[^"]*"' | cut -d'"' -f2; }
j() { python3 -c "import sys,json; d=json.load(sys.stdin); print($1)"; }

login client_a_user; CT=$(csrf client_a_user)
PRJ=$(curl -s -H "$H" -b /tmp/cj_client_a_user $M.portal.meta | j "d['message']['projects'][0]['name']")
T=$(curl -s -H "$H" -b /tmp/cj_client_a_user -H "X-Frappe-CSRF-Token: $CT" -X POST $M.portal.create \
  --data-urlencode "data={\"project\":\"$PRJ\",\"ticket_type\":\"client-service-request\",\"subject\":\"Smoke: portal request\"}" | j "d['message']['ticket']")
echo "client created: $T"
echo -n "client comment: "; curl -s -o /dev/null -w "%{http_code}\n" -H "$H" -b /tmp/cj_client_a_user -H "X-Frappe-CSRF-Token: $CT" -X POST $M.portal.add_comment -d "ticket=$T" --data-urlencode "body=hello from client"
echo -n "client hits internal API: "; curl -s -o /dev/null -w "%{http_code}\n" -H "$H" -b /tmp/cj_client_a_user "$M.tickets.get?ticket=$T"

login pm; PT=$(csrf pm)
printf '\x89PNG\r\n\x1a\n smoke' > /tmp/preview.png; echo "margin 40%" > /tmp/costing.txt
INT=$(curl -s -H "$H" -b /tmp/cj_pm -H "X-Frappe-CSRF-Token: $PT" -F "file=@/tmp/costing.txt" -F "ticket=$T" -F "visibility=Internal" $M.tickets.upload_attachment | j "d['message']['attachment']")
EXT=$(curl -s -H "$H" -b /tmp/cj_pm -H "X-Frappe-CSRF-Token: $PT" -F "file=@/tmp/preview.png" -F "ticket=$T" -F "visibility=External" $M.tickets.upload_attachment | j "d['message']['attachment']")
echo "uploaded internal=$INT external=$EXT"
echo -n "exe upload rejected: "; printf 'MZ\x90' > /tmp/a.exe; curl -s -o /dev/null -w "%{http_code}\n" -H "$H" -b /tmp/cj_pm -H "X-Frappe-CSRF-Token: $PT" -F "file=@/tmp/a.exe" -F "ticket=$T" $M.tickets.upload_attachment
echo -n "staff downloads internal: "; curl -s -H "$H" -b /tmp/cj_pm "$M.tickets.download_attachment?attachment=$INT" | head -c 20; echo
echo -n "client downloads external: "; curl -s -o /dev/null -w "%{http_code} %{content_type}\n" -H "$H" -b /tmp/cj_client_a_user "$M.portal.download_attachment?attachment=$EXT"
echo -n "client downloads internal: "; curl -s -o /dev/null -w "%{http_code}\n" -H "$H" -b /tmp/cj_client_a_user "$M.portal.download_attachment?attachment=$INT"
login client_b_user
echo -n "other client downloads external: "; curl -s -o /dev/null -w "%{http_code}\n" -H "$H" -b /tmp/cj_client_b_user "$M.portal.download_attachment?attachment=$EXT"
echo -n "other client reads ticket: "; curl -s -o /dev/null -w "%{http_code}\n" -H "$H" -b /tmp/cj_client_b_user "$M.portal.get?ticket=$T"
URL=$(curl -s -H "$H" -b /tmp/cj_pm "$M.tickets.get?ticket=$T" | j "len(d['message']['attachments'])")
echo "attachments on ticket (staff view): $URL"
login outsider
echo -n "unrelated employee downloads internal: "; curl -s -o /dev/null -w "%{http_code}\n" -H "$H" -b /tmp/cj_outsider "$M.tickets.download_attachment?attachment=$INT"
